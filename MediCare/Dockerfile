FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOST=0.0.0.0 \
    PORT=7860

WORKDIR /app

# Install CPU-only PyTorch first to keep the container image small and fast
RUN pip install --upgrade pip && \
    pip install --index-url https://download.pytorch.org/whl/cpu \
        "torch>=2.0.0" \
        "torchvision>=0.15.0"

COPY requirements.txt .
RUN pip install "pillow>=10.0.0" "numpy>=1.24.0" "pandas>=2.0.0" "rapidfuzz>=3.0.0"

COPY . .

EXPOSE 7860

CMD ["python", "-u", "app.py"]
