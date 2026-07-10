FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV NEKOCLAW_WORKSPACE=/workspace
ENV NEKOCLAW_SKILLS_DIR=/workspace/skills
ENV SCHEDULING_RCA_ACTION_BASE_URL=http://action-service:8000

WORKDIR /workspace

COPY services/nekoclaw_agent/vendor/NekoClaw /tmp/NekoClaw

RUN pip install --no-cache-dir \
    /tmp/NekoClaw \
    prompt_toolkit \
    websockets

RUN python -c "from pathlib import Path; import nekoclaw.gateway.server as s; p=Path(s.__file__); text=p.read_text(encoding='utf-8'); p.write_text(text.replace('websockets.serve(_handler, \"127.0.0.1\", opts.port', 'websockets.serve(_handler, \"0.0.0.0\", opts.port'), encoding='utf-8')"

COPY services/nekoclaw_agent/skills /workspace/skills

EXPOSE 18789

CMD ["sh", "-c", "nekoclaw gateway --port 18789 --token ${NEKOCLAW_GW_TOKEN:-demo-token} --workspace /workspace --skills-dir /workspace/skills"]
