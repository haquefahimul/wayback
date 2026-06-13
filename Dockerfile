# =============================================================================
# Dockerfile — RuSource.org Wayback Keeper
# Works on Render.com and Hugging Face Spaces (free tiers)
# =============================================================================

FROM python:3.11-slim

# Metadata
LABEL maintainer="rusource-wayback-keeper"
LABEL description="Auto-submits rusource.org pages to Wayback Machine once daily"

# Prevent Python from writing .pyc files & enable unbuffered output
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Port (7860 is default for HF Spaces; Render overrides via PORT env var)
ENV PORT=7860

# Install system deps (curl for healthcheck, gcc just in case)
RUN apt-get update && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/*

# Create non-root user (required by HF Spaces)
RUN useradd -m -u 1000 appuser

# Working directory
WORKDIR /app

# Copy requirements first for Docker layer caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY wayback_submitter.py .
COPY app.py .

# Create log directory
RUN mkdir -p /app/logs && chown -R appuser:appuser /app

# Switch to non-root user
USER appuser

# Expose the web server port
EXPOSE ${PORT}

# Healthcheck — hit the /health endpoint every 5 minutes
HEALTHCHECK --interval=300s --timeout=10s --start-period=30s --retries=3 \
    CMD curl -f http://localhost:${PORT}/health || exit 1

# Start the app with gunicorn (production WSGI server)
# Uses 1 worker since the scheduler runs in a background thread
CMD ["gunicorn", "--bind", "0.0.0.0:7860", "--workers", "1", "--threads", "4", "--timeout", "120", "app:app"]
