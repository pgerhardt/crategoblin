# crategoblin web app. Not built yet: see docs/deploy.md.
# The vision model is NOT in this image: it runs on the host (vLLM on GPU 1,
# 127.0.0.1:8000) and the container reaches it over the host network.
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*

# Run as the same uid as the host user so files in data/ stay theirs.
ARG UID=1000
RUN useradd --create-home --uid ${UID} goblin
WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[web,ocr,claude]"

# config.toml, .env and data/ are mounted from the host at run time (compose.yaml),
# never copied into the image.
USER goblin
ENV PYTHONUNBUFFERED=1
EXPOSE 8790
CMD ["cg", "serve"]
