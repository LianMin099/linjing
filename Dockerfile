FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY collect_osm.py collect_longcheng.py collect_public_notices.py demo_web.py demo_workflow.py run_pilot.py linjing_db.py import_places.py collection_jobs.py live_map.py map_config.py ui_assets.py natural_home_search.py /app/
COPY samples/pilot_osm.json samples/finals_reviewed_osm.json samples/finals_review_evidence.json samples/finals_community_addresses.json /app/samples/
RUN mkdir -p /app/data && touch /app/data/.volume-ready && chown -R 10001:10001 /app/data
ENV LJ_DB=/app/data/pilot.sqlite
VOLUME ["/app/data"]
USER 10001:10001
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s \
  CMD ["python", "-c", "import urllib.request as u; u.build_opener(u.ProxyHandler({})).open('http://127.0.0.1:8080/healthz', timeout=2).close()"]
CMD ["python", "run_pilot.py", "--host", "0.0.0.0", "--port", "8080"]
