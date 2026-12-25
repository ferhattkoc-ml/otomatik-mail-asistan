# Panel (Next.js). API adresi derleme anında sabitlenir (Next yeniden yönlendirmesi): API_URL derleme argümanı.
FROM node:22-slim AS derle
WORKDIR /panel
COPY panel/package.json panel/package-lock.json ./
RUN npm ci
COPY panel ./
ARG API_URL=http://api:8000
ENV POSTA_API_URL=$API_URL NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:22-slim
WORKDIR /panel
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1
COPY --from=derle /panel ./
RUN useradd --system --uid 10001 panel
USER panel
EXPOSE 3000
CMD ["npm", "start"]
