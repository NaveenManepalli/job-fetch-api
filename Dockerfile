FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
RUN useradd --create-home jobfetch && mkdir data && chown jobfetch data
USER jobfetch
# The container's own address. docker-compose.yml opens the port on this computer only.
ENV JOBFETCH_HOST=0.0.0.0
EXPOSE 8001
CMD ["python", "-m", "app"]
