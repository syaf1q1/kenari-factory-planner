FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Build from the project folder: docker compose -f simulator/docker-compose.yml up --build
COPY simulator/app/ app/
COPY simulator/scenarios/ scenarios/
ENV PORT=8090
EXPOSE 8090
CMD ["python", "app/server.py"]
