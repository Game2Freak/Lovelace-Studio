FROM python:3.12-alpine
WORKDIR /app
RUN pip install --no-cache-dir PyYAML==6.0.3
COPY app.py index.html capture.py /app/
CMD ["python", "-u", "/app/app.py"]
