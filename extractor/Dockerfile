FROM python:3.12-slim

# Install ffmpeg, curl and system deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    unzip \
    && rm -rf /var/lib/apt/lists/*

# Install deno (required by yt-dlp for YouTube JS extraction)
RUN curl -fsSL https://deno.land/install.sh | sh
ENV DENO_INSTALL="/root/.deno"
ENV PATH="${DENO_INSTALL}/bin:${PATH}"

WORKDIR /app

# Install Python deps (yt-dlp unpinned — always latest)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download the yt-dlp EJS challenge solver and warm up Deno's module cache.
# This bakes the compiled JS into the image so containers start instantly.
RUN yt-dlp --remote-components ejs:github --print title --no-download \
    "https://www.youtube.com/watch?v=BaW_jenozKc" 2>&1 || true

# Copy source
COPY . .

CMD ["python", "main.py"]
