FROM cloudflare/cloudflared:latest AS tunnel

FROM nginx:stable

COPY --from=tunnel /usr/local/bin/cloudflared /usr/local/bin/cloudflared
COPY start.sh /usr/local/bin/start-mithly

RUN chmod +x /usr/local/bin/start-mithly

EXPOSE 80

ENTRYPOINT ["/usr/local/bin/start-mithly"]
CMD []
