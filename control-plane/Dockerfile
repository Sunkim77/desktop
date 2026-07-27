FROM python:3.11-slim

WORKDIR /app

# Install dependencies first for better layer caching.
COPY pyproject.toml README.md ./
COPY control_plane ./control_plane
RUN pip install --no-cache-dir -e '.[postgres]'

COPY examples ./examples

EXPOSE 8000

CMD ["uvicorn", "control_plane.api:app", "--host", "0.0.0.0", "--port", "8000"]
