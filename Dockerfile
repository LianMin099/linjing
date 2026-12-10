FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY demo_web.py demo_workflow.py run_pilot.py linjing_db.py import_places.py collection_jobs.py live_map.py map_config.py ui_assets.py /app/
COPY samples/pilot_osm.json /app/samples/pilot_osm.json
RUN mkdir -p /app/data && touch /app/data/.volume-ready && chown -R 10001:10001 /app/data
USER 10001:10001
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s \
  CMD ["python", "-c", "import urllib.request as u; u.build_opener(u.ProxyHandler({})).open('http://127.0.0.1:8080/', timeout=2).close()"]
CMD ["python", "run_pilot.py", "--port", "8080"]
