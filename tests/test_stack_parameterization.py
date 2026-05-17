"""CDK assertions for stack parameterization — dual-stack coexistence.

Tests that GPGameStack derives all resource names from a configurable `prefix`
parameter, so two stacks (default + v4) can coexist in the same account.
"""

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.cdk

# Add infra/ to path so we can import stack module
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "infra"))

import aws_cdk as cdk  # noqa: E402
from aws_cdk import assertions  # noqa: E402

from stack import GPGameStack, WafStack  # noqa: E402


def _synth_stack(prefix: str | None = None) -> assertions.Template:
    """Synthesize GPGameStack with an optional prefix and return a Template."""
    app = cdk.App()
    waf = WafStack(
        app, "WafStack",
        env=cdk.Environment(account="123456789012", region="us-east-1"),
        cross_region_references=True,
    )
    kwargs = {"waf_acl_arn": waf.web_acl_arn}
    if prefix is not None:
        kwargs["prefix"] = prefix
    stack = GPGameStack(
        app, "TestStack",
        env=cdk.Environment(account="123456789012", region="us-west-2"),
        cross_region_references=True,
        **kwargs,
    )
    return assertions.Template.from_stack(stack)


class TestDefaultPrefix:
    """Default prefix ('gp-game') produces the same resource names as before."""

    def test_table_name(self):
        template = _synth_stack()
        template.has_resource_properties("AWS::DynamoDB::Table", {
            "TableName": "GPGameTable",
        })

    def test_lambda_names_use_gp_game_prefix(self):
        template = _synth_stack()
        # Check a few representative Lambda functions
        for name in ["gp-game-connect", "gp-game-message-process", "gp-game-stream-build"]:
            template.has_resource_properties("AWS::Lambda::Function", {
                "FunctionName": name,
            })

    def test_identity_pool_name(self):
        template = _synth_stack()
        template.has_resource_properties("AWS::Cognito::IdentityPool", {
            "IdentityPoolName": "GPGameIdentityPool",
        })

    def test_ws_api_name(self):
        template = _synth_stack()
        template.has_resource_properties("AWS::ApiGatewayV2::Api", {
            "Name": "gp-game-ws",
        })

    def test_http_api_name(self):
        template = _synth_stack()
        template.has_resource_properties("AWS::ApiGatewayV2::Api", {
            "Name": "gp-game-http",
        })

    def test_guardrail_name(self):
        template = _synth_stack()
        template.has_resource_properties("AWS::Bedrock::Guardrail", {
            "Name": "GPGameInputGuardrail",
        })

    def test_prompt_attack_filter_is_input_only(self):
        """PROMPT_ATTACK filter uses HIGH input strength; output strength MUST be NONE
        because AWS Bedrock rejects any other value with ValidationException
        ('PROMPT ATTACK content filter strength for response must be NONE').
        Output-side prompt-injection defence is provided by the other
        content filters and by apply_guardrail(source="OUTPUT") in Lambda
        handlers.
        """
        template = _synth_stack()
        template.has_resource_properties("AWS::Bedrock::Guardrail", {
            "ContentPolicyConfig": {
                "FiltersConfig": assertions.Match.array_with([
                    assertions.Match.object_like({
                        "Type": "PROMPT_ATTACK",
                        "InputStrength": "HIGH",
                        "OutputStrength": "NONE",
                    }),
                ]),
            },
        })

    @pytest.mark.parametrize(
        "filter_type", ["HATE", "VIOLENCE", "SEXUAL", "INSULTS", "MISCONDUCT"]
    )
    def test_content_filters_use_low_strength(self, filter_type):
        """Content filters are LOW/LOW. HIGH over-flagged routine racing vocabulary
        ('attack the corner', 'kill the lap', 'destroy the tyres') and blocked
        legitimate strategy responses.
        """
        template = _synth_stack()
        template.has_resource_properties("AWS::Bedrock::Guardrail", {
            "ContentPolicyConfig": {
                "FiltersConfig": assertions.Match.array_with([
                    assertions.Match.object_like({
                        "Type": filter_type,
                        "InputStrength": "LOW",
                        "OutputStrength": "LOW",
                    }),
                ]),
            },
        })

    def test_off_topic_requests_topic_not_present(self):
        """The off-topic-requests topic was removed because it over-flagged
        legitimate strategy answers (e.g. discussing pit-stop counts) and
        blocked them via the OUTPUT guardrail. System prompts already constrain
        agents to game topics; the remaining DENY topics (jailbreak-attempts,
        system-prompt-extraction, code-generation-requests) cover the actual
        security concerns.
        """
        template = _synth_stack()
        guardrails = template.find_resources("AWS::Bedrock::Guardrail")
        assert len(guardrails) == 1
        props = next(iter(guardrails.values()))["Properties"]
        topic_names = [
            t["Name"] for t in props["TopicPolicyConfig"]["TopicsConfig"]
        ]
        assert "off-topic-requests" not in topic_names
        assert "jailbreak-attempts" in topic_names
        assert "system-prompt-extraction" in topic_names
        assert "code-generation-requests" in topic_names

    def test_pii_name_action_is_anonymize(self):
        """Real-world driver names that participants might mention are part of
        the game theme. BLOCK prevented agents from referencing them at all;
        ANONYMIZE keeps PII protection while letting the conversation flow.
        """
        template = _synth_stack()
        template.has_resource_properties("AWS::Bedrock::Guardrail", {
            "SensitiveInformationPolicyConfig": {
                "PiiEntitiesConfig": assertions.Match.array_with([
                    assertions.Match.object_like({
                        "Type": "NAME",
                        "Action": "ANONYMIZE",
                    }),
                ]),
            },
        })

    def test_cw_namespace_in_common_env(self):
        """CW_NAMESPACE env var is set on all Lambdas."""
        template = _synth_stack()
        # Check message-process Lambda has CW_NAMESPACE
        template.has_resource_properties("AWS::Lambda::Function", {
            "FunctionName": "gp-game-message-process",
            "Environment": {"Variables": assertions.Match.object_like({
                "CW_NAMESPACE": "GPGame",
            })},
        })

    def test_lambda_prefix_output(self):
        template = _synth_stack()
        outputs = template.find_outputs("LambdaPrefix")
        assert len(outputs) == 1
        output_value = list(outputs.values())[0]["Value"]
        assert output_value == "gp-game"


class TestV4Prefix:
    """prefix='gp-game-v4' produces v4-namespaced resource names."""

    def test_table_name(self):
        template = _synth_stack(prefix="gp-game-v4")
        template.has_resource_properties("AWS::DynamoDB::Table", {
            "TableName": "GPGameV4Table",
        })

    def test_lambda_names_use_v4_prefix(self):
        template = _synth_stack(prefix="gp-game-v4")
        for name in ["gp-game-v4-connect", "gp-game-v4-message-process", "gp-game-v4-stream-build"]:
            template.has_resource_properties("AWS::Lambda::Function", {
                "FunctionName": name,
            })

    def test_identity_pool_name(self):
        template = _synth_stack(prefix="gp-game-v4")
        template.has_resource_properties("AWS::Cognito::IdentityPool", {
            "IdentityPoolName": "GPGameV4IdentityPool",
        })

    def test_ws_api_name(self):
        template = _synth_stack(prefix="gp-game-v4")
        template.has_resource_properties("AWS::ApiGatewayV2::Api", {
            "Name": "gp-game-v4-ws",
        })

    def test_http_api_name(self):
        template = _synth_stack(prefix="gp-game-v4")
        template.has_resource_properties("AWS::ApiGatewayV2::Api", {
            "Name": "gp-game-v4-http",
        })

    def test_guardrail_name(self):
        template = _synth_stack(prefix="gp-game-v4")
        template.has_resource_properties("AWS::Bedrock::Guardrail", {
            "Name": "GPGameV4InputGuardrail",
        })

    def test_cw_namespace_in_common_env(self):
        template = _synth_stack(prefix="gp-game-v4")
        template.has_resource_properties("AWS::Lambda::Function", {
            "FunctionName": "gp-game-v4-message-process",
            "Environment": {"Variables": assertions.Match.object_like({
                "CW_NAMESPACE": "GPGameV4",
            })},
        })

    def test_lambda_prefix_output(self):
        template = _synth_stack(prefix="gp-game-v4")
        outputs = template.find_outputs("LambdaPrefix")
        assert len(outputs) == 1
        output_value = list(outputs.values())[0]["Value"]
        assert output_value == "gp-game-v4"

    def test_process_fn_name_in_extra_env(self):
        """Lambdas that reference PROCESS_FUNCTION_NAME use the v4 prefix."""
        template = _synth_stack(prefix="gp-game-v4")
        template.has_resource_properties("AWS::Lambda::Function", {
            "FunctionName": "gp-game-v4-message-validate",
            "Environment": {"Variables": assertions.Match.object_like({
                "PROCESS_FUNCTION_NAME": "gp-game-v4-message-process",
            })},
        })

    def test_stream_build_rest_api_name(self):
        template = _synth_stack(prefix="gp-game-v4")
        template.has_resource_properties("AWS::ApiGateway::RestApi", {
            "Name": "gp-game-v4-stream-build",
        })

    def test_dashboard_name(self):
        template = _synth_stack(prefix="gp-game-v4")
        template.has_resource_properties("AWS::CloudWatch::Dashboard", {
            "DashboardName": "GPGameV4",
        })
