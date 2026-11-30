# Site vitrine : build Astro puis service statique par Caddy (non root, port 8080).
FROM node:26.13.1-alpine AS build
WORKDIR /app
ENV ASTRO_TELEMETRY_DISABLED=1
ARG PUBLIC_SITE_INDEXABLE=false
ARG PUBLIC_LEADS_ENABLED=false
ARG SITE_URL=https://minefleet360.dsig-consulting.com
ENV PUBLIC_SITE_INDEXABLE=$PUBLIC_SITE_INDEXABLE PUBLIC_LEADS_ENABLED=$PUBLIC_LEADS_ENABLED SITE_URL=$SITE_URL
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# Une image indexable, ou qui collecte des données, exige les décisions humaines.
RUN if [ "$PUBLIC_SITE_INDEXABLE" = true ] || [ "$PUBLIC_LEADS_ENABLED" = true ]; then npm run check:publication; fi
RUN npm run build

FROM caddy:2.11.9-alpine AS runtime
COPY --chmod=644 deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv
RUN setcap -r /usr/bin/caddy
ENV XDG_DATA_HOME=/tmp XDG_CONFIG_HOME=/tmp
USER nobody
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1:8080/healthz || exit 1
CMD ["caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]
