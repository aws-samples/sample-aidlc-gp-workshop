FROM public.ecr.aws/docker/library/python:3.12-slim

RUN apt-get update && \
    apt-get install -y --no-install-recommends curl ca-certificates && \
    curl -fsSL https://deb.nodesource.com/setup_20.x | bash - && \
    apt-get install -y --no-install-recommends nodejs && \
    rm -rf /var/lib/apt/lists/*

RUN useradd -m -s /bin/bash agent

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY agent_shared/ /app/agent_shared/
COPY . /app/
RUN chown -R agent:agent /app

USER agent
EXPOSE 8080
ENV BYPASS_TOOL_CONSENT=true
ENV CLAUDE_CODE_USE_BEDROCK=1
ENV AWS_DEFAULT_REGION=us-west-2
ENV BEDROCK_MODEL_ID=us.anthropic.claude-sonnet-4-6
CMD ["python", "main.py"]
