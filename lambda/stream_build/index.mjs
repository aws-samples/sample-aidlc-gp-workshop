/**
 * Streaming build Lambda — invokes AgentCore and streams SSE to the browser
 * via Lambda Function URL with RESPONSE_STREAM invoke mode.
 *
 * Replaces the DDB-polling approach for live build visibility.
 */

import {
  BedrockAgentCoreClient,
  InvokeAgentRuntimeCommand,
} from "@aws-sdk/client-bedrock-agentcore";
import {
  DynamoDBClient,
  GetItemCommand,
  PutItemCommand,
  UpdateItemCommand,
  QueryCommand,
} from "@aws-sdk/client-dynamodb";
import {
  CloudWatchClient,
  PutMetricDataCommand,
} from "@aws-sdk/client-cloudwatch";
import {
  BedrockRuntimeClient,
  ApplyGuardrailCommand,
  InvokeModelCommand,
} from "@aws-sdk/client-bedrock-runtime";

const REGION = process.env.AWS_REGION || "us-west-2";
const TABLE_NAME = process.env.TABLE_NAME;
const GUARDRAIL_ID = process.env.GUARDRAIL_ID || "";
const GUARDRAIL_VERSION = process.env.GUARDRAIL_VERSION || "";

// Per-agent runtime ARNs
const RUNTIME_ARNS = {
  "design-lead": process.env.DESIGN_LEAD_RUNTIME_ARN || "",
  "race-engineer": process.env.RACE_ENGINEER_RUNTIME_ARN || "",
  "build-insights": process.env.BUILD_INSIGHTS_RUNTIME_ARN || "",
  "build-qa": process.env.BUILD_INSIGHTS_RUNTIME_ARN || "",
};
function getRuntimeArn(agentType) {
  const arn = RUNTIME_ARNS[agentType] || "";
  if (!arn) throw new Error(`No runtime ARN configured for agent_type=${agentType}`);
  return arn;
}

const ddb = new DynamoDBClient({ region: REGION });
const cw = new CloudWatchClient({ region: REGION });
const bedrockRuntime = new BedrockRuntimeClient({ region: REGION });
const agentcore = new BedrockAgentCoreClient({
  region: REGION,
  requestHandler: { requestTimeout: 600_000 },
});

// Retry settings for AgentCore throttle errors
const AGENTCORE_MAX_RETRIES = 3;
const AGENTCORE_BASE_DELAY_MS = 5000; // 5s, 10s, 20s exponential backoff
const RETRYABLE_ERROR_CODES = new Set([
  "ThrottlingException", "TooManyRequestsException", "ServiceUnavailableException",
]);

async function invokeAgentWithRetry(command) {
  for (let attempt = 0; attempt <= AGENTCORE_MAX_RETRIES; attempt++) {
    try {
      return await agentcore.send(command);
    } catch (err) {
      const code = err.name || err.Code || err.__type || "";
      if (RETRYABLE_ERROR_CODES.has(code) && attempt < AGENTCORE_MAX_RETRIES) {
        const delay = AGENTCORE_BASE_DELAY_MS * (2 ** attempt);
        console.warn(`AgentCore throttled (attempt ${attempt + 1}/${AGENTCORE_MAX_RETRIES + 1}, code=${code}) — retrying in ${delay}ms`);
        await new Promise(r => setTimeout(r, delay));
        continue;
      }
      throw err;
    }
  }
}

// -- DDB helpers -------------------------------------------------------------

async function getTeamMeta(teamId) {
  const res = await ddb.send(
    new GetItemCommand({
      TableName: TABLE_NAME,
      Key: { pk: { S: `TEAM#${teamId}` }, sk: { S: "META" } },
    })
  );
  return res.Item;
}

async function updateGeneration(teamId, genSk, updates) {
  const parts = [];
  const names = {};
  const values = {};
  let i = 0;
  for (const [k, v] of Object.entries(updates)) {
    const attr = `#a${i}`;
    const val = `:v${i}`;
    parts.push(`${attr} = ${val}`);
    names[attr] = k;
    if (typeof v === "number") values[val] = { N: String(v) };
    else if (typeof v === "string") values[val] = { S: v };
    else if (typeof v === "boolean") values[val] = { BOOL: v };
    else values[val] = { S: JSON.stringify(v) };
    i++;
  }
  await ddb.send(
    new UpdateItemCommand({
      TableName: TABLE_NAME,
      Key: { pk: { S: `TEAM#${teamId}` }, sk: { S: genSk } },
      UpdateExpression: "SET " + parts.join(", "),
      ExpressionAttributeNames: names,
      ExpressionAttributeValues: values,
    })
  );
}

async function appendBuildEvents(teamId, genSk, events, currentOutput, tokensEstimated) {
  const parts = [];
  const names = {};
  const values = {};
  if (currentOutput) {
    parts.push("current_output = :out");
    values[":out"] = { S: currentOutput };
  }
  if (tokensEstimated) {
    parts.push("tokens_estimated = :tok");
    values[":tok"] = { N: String(tokensEstimated) };
  }
  if (events.length > 0) {
    parts.push(
      "build_events = list_append(if_not_exists(build_events, :empty), :evts)"
    );
    values[":empty"] = { L: [] };
    values[":evts"] = {
      L: events.slice(0, 200).map((e) => ({
        M: Object.fromEntries(
          Object.entries(e).map(([k, v]) => [
            k,
            typeof v === "number"
              ? { N: String(v) }
              : typeof v === "boolean"
              ? { BOOL: v }
              : { S: String(v) },
          ])
        ),
      })),
    };
  }
  if (parts.length === 0) return;
  await ddb.send(
    new UpdateItemCommand({
      TableName: TABLE_NAME,
      Key: { pk: { S: `TEAM#${teamId}` }, sk: { S: genSk } },
      UpdateExpression: "SET " + parts.join(", "),
      ExpressionAttributeValues: values,
    })
  );
}

// -- Chat mode DDB helpers ---------------------------------------------------

async function getLock(teamId) {
  const res = await ddb.send(
    new GetItemCommand({
      TableName: TABLE_NAME,
      Key: { pk: { S: `TEAM#${teamId}` }, sk: { S: "LOCK" } },
    })
  );
  if (!res.Item) return null;
  const expiresAt = parseInt(res.Item.expires_at?.N || "0", 10);
  if (expiresAt < Math.floor(Date.now() / 1000)) return null;
  return { nickname: res.Item.nickname?.S || "", expires_at: expiresAt };
}

async function getTeamMemberCount(teamId) {
  const res = await ddb.send(
    new QueryCommand({
      TableName: TABLE_NAME,
      KeyConditionExpression: "pk = :pk AND begins_with(sk, :prefix)",
      ExpressionAttributeValues: {
        ":pk": { S: `TEAM#${teamId}` },
        ":prefix": { S: "MEMBER#" },
      },
      Select: "COUNT",
    })
  );
  return res.Count || 0;
}

function makeMessageSk() {
  const now = new Date();
  const ts = now.toISOString().replace("Z", "").replace("T", "T");
  const uid = Array.from(crypto.getRandomValues(new Uint8Array(8)))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
  return { sk: `MSG#${ts}#${uid}`, ts };
}

async function putMessage(teamId, role, content, senderNickname = "") {
  const { sk, ts } = makeMessageSk();
  await ddb.send(
    new PutItemCommand({
      TableName: TABLE_NAME,
      Item: {
        pk: { S: `TEAM#${teamId}` },
        sk: { S: sk },
        role: { S: role },
        content: { S: content },
        sender_nickname: { S: senderNickname },
        timestamp: { S: ts },
      },
    })
  );
  return sk;
}

async function updateTeamMeta(teamId, updates) {
  const parts = [];
  const names = {};
  const values = {};
  let i = 0;
  for (const [k, v] of Object.entries(updates)) {
    const attr = `#a${i}`;
    const val = `:v${i}`;
    parts.push(`${attr} = ${val}`);
    names[attr] = k;
    if (typeof v === "number") values[val] = { N: String(v) };
    else if (typeof v === "string") values[val] = { S: v };
    else if (typeof v === "boolean") values[val] = { BOOL: v };
    else values[val] = { S: JSON.stringify(v) };
    i++;
  }
  await ddb.send(
    new UpdateItemCommand({
      TableName: TABLE_NAME,
      Key: { pk: { S: `TEAM#${teamId}` }, sk: { S: "META" } },
      UpdateExpression: "SET " + parts.join(", "),
      ExpressionAttributeNames: names,
      ExpressionAttributeValues: values,
    })
  );
}

function extractPrdContent(text) {
  const startMarker = "---PRD_CONTENT_START---";
  const endMarker = "---PRD_CONTENT_END---";
  const startIdx = text.indexOf(startMarker);
  const endIdx = text.indexOf(endMarker);
  if (startIdx === -1 || endIdx === -1 || endIdx <= startIdx) return { cleaned: text, prd: "" };
  const prd = text.slice(startIdx + startMarker.length, endIdx).trim();
  const cleaned = (text.slice(0, startIdx) + text.slice(endIdx + endMarker.length)).trim();
  return { cleaned, prd };
}

// -- Narration ---------------------------------------------------------------

function narrateEvent(event) {
  const t = event.event_type || "";
  if (t === "agent_thinking")
    return `> ${event.summary || "Thinking..."}\n`;
  if (t === "file_write") {
    const path = (event.path || "?").replace(/^\/app\//, "");
    return `> Writing ${path} (${event.line_count || 0} lines)\n`;
  }
  if (t === "code_exec") {
    const snippet = (event.snippet || "").slice(0, 80);
    const isTest = /python\s+test_|pytest/.test(snippet);
    return isTest ? `> Running tests: ${snippet.slice(0, 60)}\n` : `> Running: ${snippet.slice(0, 60)}\n`;
  }
  if (t === "code_result") {
    if (event.valid_count != null && event.total_count != null) {
      const allValid = event.valid_count === event.total_count;
      return allValid
        ? `> Tests: ${event.valid_count}/${event.total_count} valid!\n`
        : `> Tests: ${event.valid_count}/${event.total_count} valid — fixing...\n`;
    }
    if (!event.success)
      return `> Tests failed: ${(event.summary || "").slice(0, 80)} — fixing...\n`;
    return event.summary ? `> ${event.summary.slice(0, 80)}\n` : "";
  }
  if (t === "race_results")
    return `> Build complete — 24/24 scenarios valid!\n`;
  if (t === "agent_error")
    return `> Error: ${(event.error || "").slice(0, 100)}\n`;
  if (t === "file_list")
    return `> Listing files (${(event.files || []).length} found)\n`;
  return "";
}

// -- Guardrail check ---------------------------------------------------------

async function checkGuardrail(text, source = "INPUT") {
  if (!GUARDRAIL_ID || !GUARDRAIL_VERSION) return null;
  try {
    const res = await bedrockRuntime.send(
      new ApplyGuardrailCommand({
        guardrailIdentifier: GUARDRAIL_ID,
        guardrailVersion: GUARDRAIL_VERSION,
        source,
        content: [{ text: { text } }],
      })
    );
    if (res.action === "GUARDRAIL_INTERVENED") {
      const fallback = source === "OUTPUT"
        ? "Response blocked by content policy."
        : "Message blocked by content policy.";
      const blocked = res.outputs?.[0]?.text || fallback;
      console.log(`Guardrail blocked ${source} (${text.length} chars): ${text.slice(0, 80)}`);
      if (source === "OUTPUT") {
        try {
          await cw.send(new PutMetricDataCommand({
            Namespace: process.env.CW_NAMESPACE || "GPGame",
            MetricData: [{
              MetricName: "GuardrailOutputBlocked",
              Value: 1,
              Unit: "Count",
            }],
          }));
        } catch {
          // metric emission is best-effort
        }
      }
      return blocked;
    }
  } catch (err) {
    console.error(`Guardrail ${source} check failed — fail-closed:`, err.message);
    return "Content check temporarily unavailable. Please try again shortly.";
  }
  return null;
}

// -- SSE line parser ---------------------------------------------------------

function processSSELine(line) {
  const trimmed = line.trim();
  if (!trimmed.startsWith("data: ")) return null;
  try {
    return JSON.parse(trimmed.slice(6));
  } catch {
    return null;
  }
}

// -- Handler -----------------------------------------------------------------

export const handler = awslambda.streamifyResponse(
  async (event, responseStream, _context) => {
    // Parse query params (GET) or body (POST)
    let teamId, genSk, mode, chatMessage, chatNickname, sessionIdOverride, topicIndex, locale;
    if (event.queryStringParameters) {
      teamId = event.queryStringParameters.team_id;
      genSk = event.queryStringParameters.gen_sk;
      mode = event.queryStringParameters.mode || "build";
      chatMessage = event.queryStringParameters.message;
      chatNickname = event.queryStringParameters.nickname;
      sessionIdOverride = event.queryStringParameters.session_id;
      topicIndex = event.queryStringParameters.topic_index;
    }
    if (event.body) {
      try {
        const body = JSON.parse(event.isBase64Encoded
          ? Buffer.from(event.body, "base64").toString()
          : event.body);
        teamId = teamId || body.team_id;
        genSk = genSk || body.gen_sk;
        mode = mode || body.mode || "build";
        chatMessage = chatMessage || body.message;
        chatNickname = chatNickname || body.nickname;
        sessionIdOverride = sessionIdOverride || body.session_id;
        topicIndex = topicIndex ?? body.topic_index;
        locale = locale || body.locale;
      } catch {}
    }

    // Resolve locale: body > Accept-Language header > default
    if (!locale) {
      const acceptLang = (event.headers || {})["accept-language"] || "";
      for (const part of acceptLang.split(",")) {
        const code = part.trim().split(";")[0].split("-")[0].trim().toLowerCase();
        if (["en", "ko", "ja"].includes(code)) { locale = code; break; }
      }
    }
    locale = locale || "en";

    // Set SSE response headers
    const metadata = {
      statusCode: 200,
      headers: {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Headers": "Content-Type",
      },
    };
    responseStream = awslambda.HttpResponseStream.from(responseStream, metadata);

    // SSE comment padding to break Lambda's internal ~100KB streaming buffer.
    // See: "The Curious Case of SSE Streaming Agent Responses on AWS Lambda"
    // First N events get 100KB padding; remaining get 10KB tail padding.
    const HEAD_PADDING_KB = 100;
    const HEAD_PADDING_EVENTS = 3;
    const TAIL_PADDING_KB = 10;
    const headPad = `: ${" ".repeat(HEAD_PADDING_KB * 1024)}\n\n`;
    const tailPad = `: ${" ".repeat(TAIL_PADDING_KB * 1024)}\n\n`;
    let paddingCount = 0;

    const write = (type, data) => {
      const event = `data: ${JSON.stringify({ type, ...data })}\n\n`;
      const pad = paddingCount < HEAD_PADDING_EVENTS ? headPad : tailPad;
      paddingCount++;
      responseStream.write(event + pad);
    };

    // ---- Chat mode: stream spec agent responses ----
    if (mode === "chat") {
      if (!teamId || !chatMessage) {
        write("error", { message: "team_id and message required" });
        responseStream.end();
        return;
      }

      // Validate lock (skip for solo players — they always have the floor)
      const lock = await getLock(teamId);
      if (!lock || lock.nickname !== (chatNickname || "")) {
        const memberCount = await getTeamMemberCount(teamId);
        if (memberCount > 1) {
          write("error", { message: "You don't have the floor" });
          responseStream.end();
          return;
        }
      }

      const meta = await getTeamMeta(teamId);
      if (!meta) {
        write("error", { message: `Team '${teamId}' not found` });
        responseStream.end();
        return;
      }

      // Guardrail check — skip sentinels (system-generated)
      if (chatMessage !== "__RESTART_SPEC__" && chatMessage !== "__MODIFY_SPEC__") {
        const blocked = await checkGuardrail(chatMessage);
        if (blocked) {
          write("guardrail", { message: blocked });
          responseStream.end();
          return;
        }
        // Store user message
        await putMessage(teamId, "user", chatMessage, chatNickname || "");
      }

      // Reset DDB state on spec restart/modify — short-circuit without AgentCore
      if (chatMessage === "__RESTART_SPEC__" || chatMessage === "__MODIFY_SPEC__") {
        await updateTeamMeta(teamId, {
          prd_locked: false,
          prd_sections_complete: 0,
          prd_content: "",
          phase: "spec",
        });
        write("complete", {});
        responseStream.end();
        return;
      }

      const teamName = meta.team_name?.S || teamId;
      const sessionId = meta.agentcore_session_id?.S || "";
      const phase = meta.phase?.S || "formation_lap";

      // Determine agent type from phase
      let agentType = "design-lead";
      if (phase === "build") agentType = "race-engineer";

      const payloadObj = {
        message: chatMessage,
        team_name: teamName,
        agent_type: agentType,
        locale,
      };
      // Pass topic index for design-lead custom input validation
      if (agentType === "design-lead" && topicIndex != null) {
        payloadObj.topic_index = parseInt(topicIndex, 10);
      }
      const payload = JSON.stringify(payloadObj);

      let fullText = "";
      try {
        const command = new InvokeAgentRuntimeCommand({
          agentRuntimeArn: getRuntimeArn(agentType),
          payload,
          qualifier: "DEFAULT",
          runtimeSessionId: sessionId,
        });

        const response = await invokeAgentWithRetry(command);
        const body = response.response;
        let buffer = "";

        for await (const chunk of body) {
          const text =
            typeof chunk === "string"
              ? chunk
              : chunk instanceof Uint8Array
              ? new TextDecoder().decode(chunk)
              : chunk.body
              ? new TextDecoder().decode(chunk.body)
              : "";

          buffer += text;

          while (buffer.includes("\n")) {
            const idx = buffer.indexOf("\n");
            const line = buffer.slice(0, idx);
            buffer = buffer.slice(idx + 1);

            const sseEvent = processSSELine(line);
            if (!sseEvent) continue;

            const etype = sseEvent.type || "";
            if (etype === "response_delta") {
              fullText += sseEvent.content || "";
              write("delta", { content: sseEvent.content });
            } else if (etype === "response") {
              fullText = sseEvent.content || fullText;
            } else if (sseEvent.error) {
              write("error", { message: sseEvent.error });
            }
          }
        }

        // Process remaining buffer
        for (const line of buffer.split("\n")) {
          const sseEvent = processSSELine(line);
          if (!sseEvent) continue;
          if (sseEvent.type === "response") fullText = sseEvent.content || fullText;
          if (sseEvent.type === "response_delta") fullText += sseEvent.content || "";
        }
      } catch (err) {
        console.error("AgentCore chat error:", err);
        write("error", { message: err.message || "AgentCore invocation failed" });
        // Store error message for other pollers
        await putMessage(teamId, "error", "Team Principal encountered an error. Please try again.");
        responseStream.end();
        return;
      }

      // Track topic progress — count confirmed topics in the response
      const topicMatch = fullText.match(/Topic (\d) of 6 confirmed/);
      const allDone = fullText.includes("All 6 topics confirmed");
      if (topicMatch || allDone) {
        const sectionsComplete = allDone ? 6 : parseInt(topicMatch[1], 10);
        await updateTeamMeta(teamId, { prd_sections_complete: sectionsComplete });
      }

      // Extract PRD content if present — sign-off triggers build
      const { cleaned, prd } = extractPrdContent(fullText);
      if (prd) {
        // Generate a fresh build session ID
        const buildSid = crypto.randomUUID().replace(/-/g, '') + crypto.randomUUID().replace(/-/g, '').slice(0, 2);
        await updateTeamMeta(teamId, { prd_content: prd, prd_locked: true, build_session_id: buildSid });
        console.log(`PRD signed off for team ${teamId} — locked and ready to build (${prd.length} chars)`);
      }
      const responseText = prd ? cleaned : fullText;

      // OUTPUT guardrail — skip PRD sign-off path (structured markers would trip filters)
      let finalText = responseText;
      if (!prd && responseText) {
        const blocked = await checkGuardrail(responseText, "OUTPUT");
        if (blocked) {
          finalText = blocked;
          write("guardrail", { message: blocked, replace: true });
        }
      }

      // Store assistant message and pass its SK to the frontend for dedup
      let assistantSk = "";
      if (finalText) {
        assistantSk = await putMessage(teamId, "assistant", finalText);
      }

      write("complete", { message_stored: true, prd_locked: !!prd, assistant_sk: assistantSk });
      responseStream.end();
      console.log(`Chat stream complete for team ${teamId} (${fullText.length} chars)`);
      return;
    }

    // ---- Build Q&A mode: route through AgentCore build-qa agent ----
    if (mode === "build-qa") {
      if (!teamId || !chatMessage) {
        write("error", { message: "team_id and message required" });
        responseStream.end();
        return;
      }

      // Extract the user's actual question for guardrail check (after "Question: " marker)
      const questionMarker = "Question: ";
      const qIdx = chatMessage.lastIndexOf(questionMarker);
      const userQuestion = qIdx !== -1 ? chatMessage.slice(qIdx + questionMarker.length) : chatMessage;
      const blocked = await checkGuardrail(userQuestion);
      if (blocked) {
        write("guardrail", { message: blocked });
        responseStream.end();
        return;
      }

      const meta = await getTeamMeta(teamId);
      const teamName = meta?.team_name?.S || teamId;
      // Fresh session per Q&A request — build-qa is stateless, must NOT reuse design-lead session
      const qaSessionId = crypto.randomUUID().replace(/-/g, "") + crypto.randomUUID().replace(/-/g, "").slice(0, 2);

      const payload = JSON.stringify({
        message: chatMessage,
        team_name: teamName,
        agent_type: "build-qa",
        locale,
      });

      console.log(`Build Q&A: team=${teamId}, session=${qaSessionId}, message_len=${chatMessage.length}`);

      try {
        const command = new InvokeAgentRuntimeCommand({
          agentRuntimeArn: getRuntimeArn("build-qa"),
          payload,
          qualifier: "DEFAULT",
          runtimeSessionId: qaSessionId,
        });

        const response = await invokeAgentWithRetry(command);
        const body = response.response;
        let buffer = "";
        let deltasSent = false;
        let fullResponseContent = "";

        let bqChunks = 0;
        for await (const chunk of body) {
          bqChunks++;
          const text =
            typeof chunk === "string"
              ? chunk
              : chunk instanceof Uint8Array
              ? new TextDecoder().decode(chunk)
              : chunk.body
              ? new TextDecoder().decode(chunk.body)
              : "";

          if (bqChunks <= 5) console.log(`BQ chunk#${bqChunks}: len=${text.length} text=${text.slice(0, 120).replace(/\n/g, "\\n")}`);
          buffer += text;

          while (buffer.includes("\n")) {
            const idx = buffer.indexOf("\n");
            const line = buffer.slice(0, idx);
            buffer = buffer.slice(idx + 1);

            const sseEvent = processSSELine(line);
            if (!sseEvent) continue;

            console.log(`BQ event: type=${sseEvent.type} content_len=${(sseEvent.content||"").length}`);
            const etype = sseEvent.type || "";
            if (etype === "response_delta") {
              write("delta", { content: sseEvent.content });
              fullResponseContent += sseEvent.content || "";
              deltasSent = true;
            } else if (etype === "response") {
              fullResponseContent = sseEvent.content || "";
            } else if (etype === "error") {
              write("error", { message: sseEvent.message || "Unknown error" });
            }
          }
        }
        console.log(`BQ done: chunks=${bqChunks} deltasSent=${deltasSent} bufRemain=${buffer.length}`);
        // Process remaining buffer
        for (const line of buffer.split("\n")) {
          const sseEvent = processSSELine(line);
          if (!sseEvent) continue;
          if (sseEvent.type === "response_delta") {
            write("delta", { content: sseEvent.content });
            fullResponseContent += sseEvent.content || "";
            deltasSent = true;
          } else if (sseEvent.type === "response") {
            fullResponseContent = sseEvent.content || "";
          }
        }

        // Fallback: if no deltas were streamed but we have a full response, send it
        if (!deltasSent && fullResponseContent) {
          console.log(`Build Q&A: no deltas received, sending full response (${fullResponseContent.length} chars)`);
          write("delta", { content: fullResponseContent });
        }

        // OUTPUT guardrail on accumulated response
        if (fullResponseContent) {
          const blockedOutput = await checkGuardrail(fullResponseContent, "OUTPUT");
          if (blockedOutput) {
            write("guardrail", { message: blockedOutput, replace: true });
          }
        }

        write("complete", { message_stored: false });
      } catch (err) {
        console.error("Build Q&A AgentCore error:", err);
        write("error", { message: err.message || "Build Q&A failed" });
      }

      responseStream.end();
      return;
    }

    // ---- Translate Insights mode: translate cached EN insights to target locale ----
    if (mode === "translate-insights") {
      if (!locale || locale === "en") {
        write("error", { message: "No translation needed for English" });
        responseStream.end();
        return;
      }
      const textToTranslate = chatMessage;
      if (!textToTranslate) {
        write("error", { message: "No text to translate" });
        responseStream.end();
        return;
      }

      const LOCALE_NAMES = { ko: "Korean", ja: "Japanese", zh: "Simplified Chinese" };
      const targetLang = LOCALE_NAMES[locale] || locale;

      try {
        const translatePayload = {
          anthropic_version: "bedrock-2023-05-31",
          max_tokens: 2048,
          system: [
            {
              type: "text",
              text: `Translate technical build-analysis markdown into ${targetLang}. Preserve formatting (headers, bold, bullets). Keep technical terms like Q1-Q6, DNF, TDD, PRD, and spec question names in English. Output only the translation, no preamble.`,
              cache_control: { type: "ephemeral" },
            },
          ],
          messages: [{
            role: "user",
            content: textToTranslate,
          }],
        };

        const cmd = new InvokeModelCommand({
          modelId: "us.anthropic.claude-sonnet-4-6",
          contentType: "application/json",
          accept: "application/json",
          body: JSON.stringify(translatePayload),
        });

        const result = await bedrockRuntime.send(cmd);
        const resultBody = JSON.parse(new TextDecoder().decode(result.body));
        const translated = resultBody.content?.[0]?.text || "";

        if (translated) {
          write("delta", { content: translated });
          write("complete", { translated: true });
        } else {
          write("error", { message: "Translation returned empty" });
        }
      } catch (err) {
        console.error("Translation error:", err);
        write("error", { message: err.message || "Translation failed" });
      }

      responseStream.end();
      return;
    }

    // ---- Build Insights mode: structured analysis + follow-up chat ----
    if (mode === "build-insights") {
      if (!teamId || !chatMessage || !genSk) {
        write("error", { message: "team_id, message, and gen_sk required" });
        responseStream.end();
        return;
      }

      const genSkParam = genSk;

      // Guardrail check on user messages (skip __INSIGHTS__ sentinel)
      if (chatMessage !== "__INSIGHTS__") {
        const blocked = await checkGuardrail(chatMessage);
        if (blocked) {
          write("guardrail", { message: blocked });
          responseStream.end();
          return;
        }
      }

      // Check for cached insights on initial request
      if (chatMessage === "__INSIGHTS__") {
        try {
          const genRes = await ddb.send(
            new GetItemCommand({
              TableName: TABLE_NAME,
              Key: { pk: { S: `TEAM#${teamId}` }, sk: { S: genSkParam } },
              ProjectionExpression: "build_insights",
            })
          );
          const cached = genRes.Item?.build_insights?.S;
          if (cached) {
            console.log(`Build insights cache hit for ${teamId}/${genSkParam} (${cached.length} chars)`);
            write("delta", { content: cached });
            write("complete", { cached: true });
            responseStream.end();
            return;
          }
        } catch (err) {
          console.warn("Failed to check insights cache:", err.message);
        }
      }

      // Build session ID for STM memory: insights-{team_id}-{nickname}-{gen_sk}
      const insightsNickname = chatNickname || "player";
      const insightsSessionId = `insights-${teamId}-${insightsNickname}-${genSkParam}`
        .replace(/[^a-zA-Z0-9_-]/g, "_")
        .slice(0, 64);

      // Build full context from GEN# item + META (used for both initial and follow-up)
      let buildContext = "";
      try {
        const [genRes, metaRes] = await Promise.all([
          ddb.send(new GetItemCommand({
            TableName: TABLE_NAME,
            Key: { pk: { S: `TEAM#${teamId}` }, sk: { S: genSkParam } },
          })),
          getTeamMeta(teamId),
        ]);

        const genItem = genRes.Item;
        if (!genItem) {
          write("error", { message: "Generation not found" });
          responseStream.end();
          return;
        }

        // Extract spec decisions from META (stored as JSON string, not DDB List)
        let specDecisions = [];
        const specRaw = metaRes?.spec_decisions?.S || "";
        if (specRaw) {
          try { specDecisions = JSON.parse(specRaw); } catch {}
        }

        // Extract race results from GEN# response
        const response = genItem.response?.S || "";
        let raceResults = [];
        const rrStart = response.indexOf("---RACE_RESULTS_START---");
        const rrEnd = response.indexOf("---RACE_RESULTS_END---");
        if (rrStart !== -1 && rrEnd !== -1) {
          try {
            raceResults = JSON.parse(response.slice(rrStart + 24, rrEnd).trim());
          } catch {}
        }

        const approach = genItem.approach?.S || "unknown";
        const methodology = genItem.methodology?.S || "unknown";
        const totalRaceTime = parseFloat(genItem.total_race_time_s?.N || "0");
        const dnfCount = parseInt(genItem.dnf_count?.N || "0", 10);
        const tokensUsed = parseInt(genItem.tokens_used?.N || "0", 10);

        // Build duration
        const startedAt = genItem.started_at?.S || "";
        const completedAt = genItem.completed_at?.S || "";
        let buildDuration = 0;
        if (startedAt && completedAt) {
          buildDuration = Math.round((new Date(completedAt + "Z").getTime() - new Date(startedAt + "Z").getTime()) / 1000);
        }

        // Code files with content from build_events
        const buildEvents = genItem.build_events?.L || [];
        const codeFiles = buildEvents
          .filter(e => e.M?.event_type?.S === "file_write")
          .map(e => ({
            path: e.M?.path?.S || "unknown",
            line_count: parseInt(e.M?.line_count?.N || "0", 10),
            content: e.M?.content?.S || "",
          }));

        // Format time
        const hours = Math.floor(totalRaceTime / 3600);
        const mins = Math.floor((totalRaceTime % 3600) / 60);
        const secs = Math.floor(totalRaceTime % 60);
        const timeFmt = hours > 0 ? `${hours}h ${mins}m ${secs}s` : `${mins}m ${secs}s`;

        // Spec questions with options (mirrors TOPIC_QUESTIONS from prd_builder.py)
        const SPEC_QUESTIONS = [
          { name: "Risk Profile", ask: "How much risk should your strategist take? On a scale of 1 (play it safe) to 10 (send it), where does your product sit?", options: ["1-2: Play it safe", "3-4: Cautious", "5-6: Balanced", "7-8: Aggressive", "9-10: Send it"] },
          { name: "Pit Stop Budget", ask: "What's the maximum number of stops your strategist should plan for?", options: ["1 stop maximum", "Up to 2 stops", "No limit — the AI decides", "As few as possible"] },
          { name: "Weather Gamble", ask: "When rain comes, does your strategist react immediately or gamble? On a scale of 1 (pit immediately) to 5 (gamble — stay out)?", options: ["1: Pit immediately", "2: React quickly", "3: Wait and see", "4: Hold position", "5: Gamble — stay out"] },
          { name: "Strategic Priorities", ask: "Rank these priorities from most to least important.", options: ["Tyre life", "Adaptability", "Aggression windows"] },
          { name: "Implementation Approach", ask: "How should the Race Engineer build your strategist?", options: ["LLM-based", "Heuristic", "Dynamic Programming", "Enumerate & Simulate"] },
          { name: "Coding Methodology", ask: "How should the Race Engineer write your code?", options: ["TDD — tests first, then code to pass", "Diff & Review — code first, then review and iterate"] },
        ];

        const specLines = SPEC_QUESTIONS.map((q, i) => {
          const choice = specDecisions[i] || "N/A";
          return `**Q${i+1}: ${q.name}**\n  Question: ${q.ask}\n  Options: ${q.options.join(" | ")}\n  Player's choice: ${choice}`;
        }).join("\n");

        let finishes = 0;
        const raceLines = raceResults.map(r => {
          if (r.valid === false) {
            return `  R${r.round || "?"} ${r.name || "?"}: FAILED`;
          }
          finishes++;
          return `  R${r.round || "?"} ${r.name || "?"}: ${(r.time || 0).toFixed(1)}s (${r.pit_stops ?? "?"} stops)`;
        }).join("\n");

        const codeSection = codeFiles.map(f => {
          if (f.content) {
            return `### ${f.path} (${f.line_count} lines)\n\`\`\`python\n${f.content}\n\`\`\``;
          }
          return `### ${f.path} (${f.line_count} lines)\n  (content not available)`;
        }).join("\n\n");

        buildContext = `## Spec Decisions (the 6 choices the player made)\n${specLines}\n\n## Race Results\n- Total Time: ${timeFmt} (${totalRaceTime.toFixed(1)}s)\n- Failed Races: ${dnfCount}/24\n- Finished Races: ${finishes}/24\n\n### Race-by-Race\n${raceLines}\n\n## Build Stats\n- Approach: ${approach}\n- Methodology: ${methodology}\n- Tokens Used: ${tokensUsed.toLocaleString()}\n- Build Duration: ${buildDuration}s\n\n## Generated Code\n${codeSection || "  No code files available"}`;

      } catch (err) {
        console.error("Failed to build insights context:", err);
        write("error", { message: "Failed to load build data for insights" });
        responseStream.end();
        return;
      }

      // Build the agent message
      let agentMessage;
      if (chatMessage === "__INSIGHTS__") {
        agentMessage = `__INSIGHTS__\n\n${buildContext}\n\nAnalyze this build. Focus your insights on which spec choices helped and which ones the player should change next iteration.`;
      } else {
        // Follow-up: include full build context + cached analysis + the question
        let cachedAnalysis = "";
        try {
          const genRes = await ddb.send(
            new GetItemCommand({
              TableName: TABLE_NAME,
              Key: { pk: { S: `TEAM#${teamId}` }, sk: { S: genSkParam } },
              ProjectionExpression: "build_insights",
            })
          );
          cachedAnalysis = genRes.Item?.build_insights?.S || "";
        } catch (err) {
          console.warn("Failed to fetch cached insights for follow-up context:", err.message);
        }
        agentMessage = `[Build context]\n${buildContext}\n\n[Previous analysis]\n${cachedAnalysis}\n\n[Follow-up question]\n${chatMessage}`;
      }

      const payload = JSON.stringify({
        message: agentMessage,
        team_name: (await getTeamMeta(teamId))?.team_name?.S || teamId,
        agent_type: "build-insights",
        locale: "en",
      });

      console.log(`Build Insights: team=${teamId} gen=${genSkParam} session=${insightsSessionId} msg_len=${agentMessage.length} is_initial=${chatMessage === "__INSIGHTS__"}`);

      let fullResponseContent = "";
      try {
        const command = new InvokeAgentRuntimeCommand({
          agentRuntimeArn: getRuntimeArn("build-insights"),
          payload,
          qualifier: "DEFAULT",
          runtimeSessionId: insightsSessionId,
        });

        const response = await invokeAgentWithRetry(command);
        const body = response.response;
        let buffer = "";
        let deltasSent = false;

        for await (const chunk of body) {
          const text =
            typeof chunk === "string"
              ? chunk
              : chunk instanceof Uint8Array
              ? new TextDecoder().decode(chunk)
              : chunk.body
              ? new TextDecoder().decode(chunk.body)
              : "";

          buffer += text;

          while (buffer.includes("\n")) {
            const idx = buffer.indexOf("\n");
            const line = buffer.slice(0, idx);
            buffer = buffer.slice(idx + 1);

            const sseEvent = processSSELine(line);
            if (!sseEvent) continue;

            const etype = sseEvent.type || "";
            if (etype === "response_delta") {
              write("delta", { content: sseEvent.content });
              fullResponseContent += sseEvent.content || "";
              deltasSent = true;
            } else if (etype === "response") {
              if (!deltasSent) fullResponseContent = sseEvent.content || "";
            } else if (etype === "error") {
              write("error", { message: sseEvent.message || "Unknown error" });
            }
          }
        }

        // Process remaining buffer
        for (const line of buffer.split("\n")) {
          const sseEvent = processSSELine(line);
          if (!sseEvent) continue;
          if (sseEvent.type === "response_delta") {
            write("delta", { content: sseEvent.content });
            fullResponseContent += sseEvent.content || "";
            deltasSent = true;
          } else if (sseEvent.type === "response") {
            if (!deltasSent) fullResponseContent = sseEvent.content || "";
          }
        }

        // Fallback: if no deltas were streamed but we have a full response, send it
        if (!deltasSent && fullResponseContent) {
          write("delta", { content: fullResponseContent });
        }

        // No OUTPUT guardrail here: insights legitimately quotes back the
        // player's own generated code in the "What Worked / What to Change"
        // breakdown, which trips the `code-generation-requests` topic policy
        // and produces "Response blocked by content policy." on benign
        // analyses. INPUT guardrail still runs on follow-up questions, and
        // the upstream race-engineer build path is the only legitimate
        // code-emission route — its output is already vetted.

        // Cache initial insights in DDB
        if (chatMessage === "__INSIGHTS__" && fullResponseContent) {
          try {
            await updateGeneration(teamId, genSkParam, { build_insights: fullResponseContent });
            console.log(`Cached build insights for ${teamId}/${genSkParam} (${fullResponseContent.length} chars)`);
          } catch (err) {
            console.warn("Failed to cache build insights:", err.message);
          }
        }

        write("complete", { message_stored: false });
      } catch (err) {
        console.error("Build Insights AgentCore error:", err);
        write("error", { message: err.message || "Build insights failed" });
      }

      responseStream.end();
      return;
    }

    // ---- Build mode (original path) ----
    if (!teamId || !genSk) {
      write("error", { message: "team_id and gen_sk required" });
      responseStream.end();
      return;
    }

    // Read team meta
    const meta = await getTeamMeta(teamId);
    if (!meta) {
      write("error", { message: `Team '${teamId}' not found` });
      responseStream.end();
      return;
    }

    const prdContent = meta.prd_content?.S || "";
    const teamName = meta.team_name?.S || teamId;
    // Prefer per-build session ID from query param (fresh each build),
    // fall back to META fields for backwards compatibility.
    const sessionId = sessionIdOverride || meta.build_session_id?.S || meta.agentcore_session_id?.S || "";

    // Read the generation item to get the explicit approach + methodology for this build
    let buildApproach = "";
    let buildMethodology = "";
    try {
      const genRes = await ddb.send(
        new GetItemCommand({
          TableName: TABLE_NAME,
          Key: { pk: { S: `TEAM#${teamId}` }, sk: { S: genSk } },
          ProjectionExpression: "approach, methodology",
        })
      );
      buildApproach = genRes.Item?.approach?.S || "";
      buildMethodology = genRes.Item?.methodology?.S || "";
    } catch (err) {
      console.warn("Failed to read generation approach/methodology:", err.message);
    }
    console.log(`Build session: ${sessionId} (override=${!!sessionIdOverride}), PRD: ${prdContent.length} chars, approach: ${buildApproach || "auto-detect"}, methodology: ${buildMethodology || "auto-detect"}`);

    if (!prdContent) {
      write("error", { message: "No PRD content found — complete spec first" });
      await updateGeneration(teamId, genSk, {
        status: "failed",
        error: "No PRD found. Complete the spec phase first.",
      });
      responseStream.end();
      return;
    }

    write("status", { message: "Invoking Race Engineer agent..." });

    // Invoke AgentCore — include explicit approach so the Race Engineer uses the correct one
    const payloadObj = {
      message: `__BUILD__\n\n---PRD_CONTENT_START---\n${prdContent}\n---PRD_CONTENT_END---`,
      team_name: teamName,
      agent_type: "race-engineer",
      locale,
    };
    if (buildApproach) {
      payloadObj.approach = buildApproach;
    }
    if (buildMethodology) {
      payloadObj.methodology = buildMethodology;
    }
    const payload = JSON.stringify(payloadObj);

    let fullText = "";
    let currentOutput = "> Initialising Race Engineer...\n";
    let totalChars = currentOutput.length;
    let agentUsage = null;
    let totalCostUsd = null;
    let numTurns = 0;
    let estimatedTokens = 0;
    let earlyExitResultsJson = null;
    const pendingEvents = [];

    // Periodic DDB flush
    let lastFlush = Date.now();
    const FLUSH_INTERVAL_MS = 1000;

    async function flushToDDB() {
      if (!currentOutput && pendingEvents.length === 0 && totalChars === 0) return;
      const tokensEstimated = Math.floor(totalChars / 3.5) + pendingEvents.length * 500;
      // Snapshot and clear events before the async call to prevent double-flush
      const eventsSnapshot = pendingEvents.splice(0, pendingEvents.length);
      try {
        await appendBuildEvents(teamId, genSk, eventsSnapshot, currentOutput, tokensEstimated);
      } catch (err) {
        console.error("DDB flush error:", err);
      }
      lastFlush = Date.now();
    }

    // Background timer: flushes DDB and appends heartbeat messages during cold-start
    // (the for-await loop blocks until AgentCore sends the first chunk, which can take 55-200s)
    let receivedFirstEvent = false;
    const buildStartTime = Date.now();
    let timerTickCount = 0;
    const flushTimer = setInterval(() => {
      timerTickCount++;
      if (!receivedFirstEvent) {
        const elapsed = Math.round((Date.now() - buildStartTime) / 1000);
        if (elapsed >= 10) {
          currentOutput = `> Initialising Race Engineer...\n> Agent is generating code... (${elapsed}s)\n`;
        }
      }
      if (timerTickCount <= 5 || timerTickCount % 10 === 0) {
        console.log(`FLUSH_TIMER tick=${timerTickCount} team=${teamId} co_len=${currentOutput.length} events=${pendingEvents.length} firstEvent=${receivedFirstEvent}`);
      }
      flushToDDB().catch(err => console.error("Timer DDB flush error:", err));
    }, FLUSH_INTERVAL_MS);

    // Immediate flush — write seed message to DDB before AgentCore call
    console.log(`IMMEDIATE_FLUSH team=${teamId} co_len=${currentOutput.length}`);
    await flushToDDB();
    console.log(`IMMEDIATE_FLUSH_DONE team=${teamId}`);

    try {
      const command = new InvokeAgentRuntimeCommand({
        agentRuntimeArn: getRuntimeArn("race-engineer"),
        payload,
        qualifier: "DEFAULT",
        runtimeSessionId: sessionId,
      });

      const response = await invokeAgentWithRetry(command);
      console.log(`AGENTCORE_RESPONSE_RECEIVED team=${teamId}`);
      const body = response.response;

      // Read the SSE stream
      let buffer = "";
      for await (const chunk of body) {
        // chunk may be Uint8Array or object with body
        const text =
          typeof chunk === "string"
            ? chunk
            : chunk instanceof Uint8Array
            ? new TextDecoder().decode(chunk)
            : chunk.body
            ? new TextDecoder().decode(chunk.body)
            : "";

        buffer += text;

        while (buffer.includes("\n")) {
          const idx = buffer.indexOf("\n");
          const line = buffer.slice(0, idx);
          buffer = buffer.slice(idx + 1);

          const event = processSSELine(line);
          if (!event) continue;

          const etype = event.type || "";

          if (etype === "response_delta") {
            fullText += event.content || "";
            write("delta", { content: event.content });
          } else if (etype === "build_event") {
            const eventType = event.event_type || "";
            // Stream to browser immediately
            write("build_event", event);

            if (eventType !== "text_delta") {
              console.log(`BUILD_STEP team=${teamId} type=${eventType} elapsed=${event.elapsed_ms || 0}ms ${event.path || event.snippet || event.step || ""}`);
            }

            if (eventType === "text_delta") {
              const text = event.content || "";
              if (!receivedFirstEvent && text) receivedFirstEvent = true;
              // Don't append raw agent text to currentOutput — it contains code
              // blocks and verbose narration. The build log uses only narrated events.
              totalChars += text.length;
            } else if (eventType === "race_results" && event.results_json) {
              earlyExitResultsJson = event.results_json;
              console.log(`BUILD_STEP team=${teamId} type=race_results elapsed=${event.elapsed_ms || 0}ms json_len=${event.results_json.length}`);
              const narration = narrateEvent(event);
              if (narration) currentOutput += narration;
            } else if (eventType === "agent_thinking") {
              // Thinking events go to narration only — not stored in build_events
              if (!receivedFirstEvent) receivedFirstEvent = true;
              const narration = narrateEvent(event);
              if (narration) currentOutput += narration;
            } else {
              // Only mark first event on content-bearing events, not timing
              if (!receivedFirstEvent && eventType !== "timing") receivedFirstEvent = true;
              const clean = { ...event };
              delete clean.type;
              pendingEvents.push(clean);
              const narration = narrateEvent(event);
              if (narration) currentOutput += narration;
            }
          } else if (etype === "response") {
            fullText = event.content || fullText;
            if (event.usage) agentUsage = event.usage;
            if (event.total_cost_usd != null) totalCostUsd = event.total_cost_usd;
            if (event.num_turns) numTurns = event.num_turns;
            if (event.estimated_tokens) estimatedTokens = event.estimated_tokens;
          } else if (event.error) {
            write("error", { message: event.error });
          }

          // Periodic DDB flush — fire-and-forget to avoid blocking SSE stream
          if (Date.now() - lastFlush > FLUSH_INTERVAL_MS) {
            flushToDDB().catch(err => console.error("Background DDB flush error:", err));
            lastFlush = Date.now();
          }
        }
      }

      // Process remaining buffer — extract ALL fields, not just fullText
      for (const line of buffer.split("\n")) {
        const event = processSSELine(line);
        if (!event) continue;
        if (event.type === "response") {
          fullText = event.content || fullText;
          if (event.usage) agentUsage = event.usage;
          if (event.total_cost_usd != null) totalCostUsd = event.total_cost_usd;
          if (event.num_turns) numTurns = event.num_turns;
          if (event.estimated_tokens) estimatedTokens = event.estimated_tokens;
        }
        if (event.type === "response_delta") fullText += event.content || "";
      }
      clearInterval(flushTimer);
    } catch (err) {
      clearInterval(flushTimer);
      console.error("AgentCore error:", err);
      write("error", { message: err.message || "AgentCore invocation failed" });
      await updateGeneration(teamId, genSk, {
        status: "failed",
        error: (err.message || "AgentCore invocation failed").slice(0, 500),
      });
      responseStream.end();
      return;
    }

    console.log(`AgentCore stream ended: fullText=${fullText.length} chars, currentOutput=${currentOutput.length} chars, events=${pendingEvents.length}`);

    // Final DDB flush
    await flushToDDB();

    // Extract race results from response and persist to META
    // Primary: parse from fullText. Fallback: use earlyExitResultsJson (dedicated build_event).
    let raceMetrics = null;
    let raceResultsJson = null;
    const rrStart = fullText.indexOf("---RACE_RESULTS_START---");
    const rrEnd = fullText.indexOf("---RACE_RESULTS_END---");
    if (rrStart !== -1 && rrEnd !== -1 && rrEnd > rrStart) {
      raceResultsJson = fullText.slice(rrStart + "---RACE_RESULTS_START---".length, rrEnd).trim();
    } else if (earlyExitResultsJson) {
      raceResultsJson = earlyExitResultsJson;
      console.log(`Using earlyExitResultsJson fallback (${raceResultsJson.length} chars) — response event missing markers`);
    }
    if (raceResultsJson) {
      try {
        const raceResults = JSON.parse(raceResultsJson);

        // Compute per-build metrics from race results
        if (Array.isArray(raceResults)) {
          let totalRaceTime = 0;
          let dnfCount = 0;
          for (const r of raceResults) {
            if (r.valid === false || r.time === 0) {
              dnfCount++;
            } else {
              totalRaceTime += r.time || 0;
            }
          }
          raceMetrics = { total_race_time_s: Math.round(totalRaceTime * 1000) / 1000, dnf_count: dnfCount };

          // Only update META race_results if this build is better than existing
          const existingRr = meta.race_results?.S || "";
          let shouldUpdateMeta = true;
          if (existingRr) {
            try {
              const existing = JSON.parse(existingRr);
              const existingTime = existing.reduce((sum, r) => sum + (r.valid !== false && r.time ? r.time : 0), 0);
              if (existingTime > 0 && existingTime <= totalRaceTime) {
                shouldUpdateMeta = false;
                console.log(`Keeping existing race_results (${existingTime.toFixed(1)}s <= ${totalRaceTime.toFixed(1)}s)`);
              }
            } catch { /* overwrite if existing is invalid */ }
          }
          if (shouldUpdateMeta) {
            await updateTeamMeta(teamId, { race_results: raceResultsJson });
            console.log(`Persisted race results for team ${teamId} (${raceResultsJson.length} chars, ${totalRaceTime.toFixed(1)}s)`);
          }

          // Write all-time leaderboard record for builds with 24 race entries
          if (raceResults.length === 24) {
            const now = new Date().toISOString();
            try {
              await ddb.send(
                new PutItemCommand({
                  TableName: TABLE_NAME,
                  Item: {
                    pk: { S: "ALLTIME" },
                    sk: { S: `RUN#${now}#${teamId}` },
                    team_id: { S: teamId },
                    team_name: { S: teamName },
                    total_time_s: { N: String(Math.round(totalRaceTime * 1000) / 1000) },
                    dnf_count: { N: String(dnfCount) },
                    approach: { S: buildApproach || "unknown" },
                    completed_at: { S: now },
                    race_results: { S: raceResultsJson },
                  },
                })
              );
              console.log(`All-time leaderboard record written for team ${teamId}: ${Math.round(totalRaceTime * 1000) / 1000}s (${dnfCount} DNFs)`);
            } catch (atErr) {
              console.warn(`Failed to write all-time leaderboard record:`, atErr.message);
            }
          } else {
            console.log(`Skipping all-time record: raceResults.length=${raceResults.length} (expected 24)`);
          }
        }
      } catch (e) {
        console.warn(`Invalid race results JSON for team ${teamId}:`, e.message);
      }
    }

    // Mark generation complete — use actual token counts from AgentCore SDK usage,
    // then agent-side estimate (tracked from all message content), then crude fallback
    const inputTokens = agentUsage?.input_tokens || 0;
    const outputTokens = agentUsage?.output_tokens || 0;
    const tokensUsed = (inputTokens + outputTokens) > 0
      ? inputTokens + outputTokens
      : estimatedTokens > 0
        ? estimatedTokens
        : (Math.floor(fullText.length / 3.5) + 1_000);
    console.log(`TOKEN_TRACKING team=${teamId} source=${(inputTokens + outputTokens) > 0 ? "sdk_usage" : estimatedTokens > 0 ? "agent_estimate" : "crude_fallback"} input=${inputTokens} output=${outputTokens} estimated=${estimatedTokens} final=${tokensUsed}`);
    const completedAt = new Date().toISOString().replace("Z", "");
    const lines = fullText.trim().split("\n").filter(Boolean);
    const summary = lines[0]?.slice(0, 200) || "Build complete";

    const genUpdate = {
      status: "complete",
      tokens_used: tokensUsed,
      completed_at: completedAt,
      summary,
      response: fullText,
    };
    if (totalCostUsd != null) genUpdate.total_cost_usd = totalCostUsd;
    if (numTurns) genUpdate.num_turns = numTurns;
    if (raceMetrics) {
      genUpdate.total_race_time_s = raceMetrics.total_race_time_s;
      genUpdate.dnf_count = raceMetrics.dnf_count;
    }
    await updateGeneration(teamId, genSk, genUpdate);

    // Deduct tokens from budget atomically (prevents lost-update race on concurrent builds)
    await ddb.send(
      new UpdateItemCommand({
        TableName: TABLE_NAME,
        Key: { pk: { S: `TEAM#${teamId}` }, sk: { S: "META" } },
        UpdateExpression: "SET token_budget = if_not_exists(token_budget, :init) - :t, phase = :p",
        ExpressionAttributeValues: { ":t": { N: String(tokensUsed) }, ":init": { N: "50000" }, ":p": { S: "build" } },
      })
    );

    write("complete", {
      tokens_used: tokensUsed,
      total_cost_usd: totalCostUsd,
      num_turns: numTurns,
      summary,
    });
    responseStream.end();

    // Emit CloudWatch metrics
    const buildDuration = (Date.now() - (new Date(meta.build_started_at?.S || completedAt).getTime())) / 1000;
    try {
      await cw.send(new PutMetricDataCommand({
        Namespace: process.env.CW_NAMESPACE || "GPGame",
        MetricData: [
          { MetricName: "BuildCompleted", Value: 1, Unit: "Count" },
          { MetricName: "BuildDurationSeconds", Value: buildDuration || 0, Unit: "Seconds" },
          { MetricName: "TokensUsed", Value: tokensUsed, Unit: "Count" },
        ],
      }));
    } catch (cwErr) {
      console.warn("Failed to emit CloudWatch metrics:", cwErr.message);
    }

    console.log(
      `Build complete for team ${teamId}: ${tokensUsed} tokens used`
    );
  }
);
