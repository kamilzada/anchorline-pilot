FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY anchorline ./anchorline
ENV DB_PATH=/data/anchorline.db
EXPOSE 8000
CMD ["sh","-c","uvicorn anchorline.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
