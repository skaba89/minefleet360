import { defineConfig } from 'astro/config';

export default defineConfig({
  site: process.env.SITE_URL || 'https://minefleet360.dsig-consulting.com',
  output: 'static',
  trailingSlash: 'always',
  devToolbar: { enabled: false },
  // CSP stricte (deploy/Caddyfile) : aucun style ni script intégré à la page.
  build: { inlineStylesheets: 'never' },
});
