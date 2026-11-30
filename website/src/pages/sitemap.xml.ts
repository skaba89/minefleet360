import type { APIRoute } from 'astro';
import { href, isListed, langs, pages } from '../lib/data';

export const GET: APIRoute = ({ site }) => {
  const abs = (path: string) => new URL(path, site).href;
  const urls = pages.filter(isListed).flatMap((page) =>
    langs.map((lang) => {
      const alternates = langs.map((l) => `<xhtml:link rel="alternate" hreflang="${l}" href="${abs(href(page, l))}"/>`).join('');
      return `<url><loc>${abs(href(page, lang))}</loc>${alternates}</url>`;
    }),
  );
  return new Response(
    `<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">${urls.join('')}</urlset>`,
    { headers: { 'Content-Type': 'application/xml' } },
  );
};
