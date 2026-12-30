FROM python:3.12-alpine
WORKDIR /app
RUN pip install --no-cache-dir PyYAML==6.0.3 websockets==16.0
COPY app.py index.html capture.py dashboard_manager.py manager.js /app/
CMD ["python", "-u", "/app/app.py"]
