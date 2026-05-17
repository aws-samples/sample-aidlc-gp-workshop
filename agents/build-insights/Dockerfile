FROM public.ecr.aws/docker/library/python:3.12-slim

RUN useradd -m -s /bin/bash agent

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY agent_shared/ /app/agent_shared/
COPY . /app/
RUN chown -R agent:agent /app

USER agent
EXPOSE 8080
ENV AWS_DEFAULT_REGION=us-west-2
CMD ["python", "main.py"]
