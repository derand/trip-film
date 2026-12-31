# Everything the skill needs, for people who do not want ffmpeg and Python packages on their system.
# Media, project and skill are mounted at run time; nothing is downloaded after the build.
FROM python:3.12-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir "numpy>=1.26,<3" "Pillow>=10,<13"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /project
ENTRYPOINT ["python", "/skill/scripts/tf.py"]
