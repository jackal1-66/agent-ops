# Only a file, no program: Kubernetes mounts the image as a read-only folder (image volume).
FROM scratch
COPY model.gguf /model.gguf
