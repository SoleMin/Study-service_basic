FROM python:3.11-slim
WORKDIR /app
# CPU용 torch를 먼저 깐다 (기본 torch는 GPU 라이브러리까지 받아 이미지가 몇 GB 더 커진다)
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY hybrid.py reindex.py ./
COPY app/ app/
# 위키, 모델, 색인은 이미지에 넣지 않는다: 위키는 ConfigMap, 모델과 색인은 PVC(/data)로 들어온다
# API 키도 이미지에 없다: Secret이 환경변수로 넣어 준다
ENV HF_HOME=/data/models CHROMA_DIR=/data/index DOCS_DIR=/wiki OMP_NUM_THREADS=4 PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
