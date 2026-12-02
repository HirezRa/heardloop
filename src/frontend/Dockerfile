FROM node:26-alpine@sha256:9bd229b644e391df00fb989efa732335aefc6170a05d8c163c5c8ca9870da401 AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.31-alpine@sha256:b5047b9b76845eac124358373c6852377c52e4b05834a47647e955dd91cb8f1e AS runtime
# nginx.conf is a template: the image entrypoint fills in ${BACKUP_UPLOAD_MAX_MB} and writes
# /etc/nginx/conf.d/default.conf at start (only variables matching the filter are replaced, so $host etc. stay).
ENV BACKUP_UPLOAD_MAX_MB=4096 \
    NGINX_ENVSUBST_FILTER=^BACKUP_UPLOAD_
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
