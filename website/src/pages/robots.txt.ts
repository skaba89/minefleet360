import type { APIRoute } from 'astro';
import { indexable } from '../lib/data';

export const GET: APIRoute = ({ site }) =>
  new Response(indexable ? `User-agent: *\nAllow: /\nSitemap: ${new URL('sitemap.xml', site)}\n` : 'User-agent: *\nDisallow: /\n');
