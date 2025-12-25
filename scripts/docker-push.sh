#!/usr/bin/env bash
set -euo pipefail

DOCKERHUB_USER="${DOCKERHUB_USER:-}"  # required
IMAGE_NAME="${IMAGE_NAME:-map-bst-route}"
TAG="${TAG:-latest}"
ALSO_TAG_LATEST="${ALSO_TAG_LATEST:-1}"
PLATFORM="${PLATFORM:-}"

if [[ -z "${DOCKERHUB_USER}" ]]; then
  echo "ERROR: DOCKERHUB_USER is required (your Docker Hub username or org)." >&2
  echo "Example: DOCKERHUB_USER=myuser TAG=v1.0.0 ./scripts/docker-push.sh" >&2
  exit 1
fi

IMAGE_REF="${DOCKERHUB_USER}/${IMAGE_NAME}:${TAG}"

# Build
if [[ -n "${PLATFORM}" ]]; then
  docker build --platform "${PLATFORM}" -t "${IMAGE_REF}" .
else
  docker build -t "${IMAGE_REF}" .
fi

# Push
docker push "${IMAGE_REF}"

# Optionally also tag/push :latest
if [[ "${TAG}" != "latest" && "${ALSO_TAG_LATEST}" == "1" ]]; then
  LATEST_REF="${DOCKERHUB_USER}/${IMAGE_NAME}:latest"
  docker tag "${IMAGE_REF}" "${LATEST_REF}"
  docker push "${LATEST_REF}"
  echo "Pushed: ${IMAGE_REF} and ${LATEST_REF}"
else
  echo "Pushed: ${IMAGE_REF}"
fi

echo "Done."
