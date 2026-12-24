import type { NextRequest } from 'next/server';

/**
 * Forwards /api/* to the Keel backend.
 *
 * The browser only ever talks to this origin, so the backend can stay on a
 * private network and its API key never reaches the client. Responses are
 * passed through as streams, which the assistant relies on.
 */

export const dynamic = 'force-dynamic';

const BACKEND_URL = (process.env.BACKEND_URL ?? 'http://localhost:8000').replace(/\/$/, '');
const PASSED_BACK = ['content-type', 'content-disposition', 'cache-control', 'retry-after', 'x-request-id'];

async function forward(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  // This proxy adds the API key, so another website must not be able to use it.
  const site = request.headers.get('sec-fetch-site');
  if (request.method !== 'GET' && site && site !== 'same-origin') {
    return Response.json({ detail: 'Cross-site requests are not allowed.' }, { status: 403 });
  }

  const { path } = await params;
  const target = `${BACKEND_URL}/api/${path.map(encodeURIComponent).join('/')}${request.nextUrl.search}`;
  const headers = new Headers({ 'content-type': 'application/json' });
  if (process.env.KEEL_API_KEY) headers.set('authorization', `Bearer ${process.env.KEEL_API_KEY}`);

  try {
    const response = await fetch(target, {
      method: request.method,
      headers,
      body: request.method === 'GET' ? undefined : await request.text(),
      cache: 'no-store',
      signal: request.signal,
    });
    const passed = new Headers();
    for (const name of PASSED_BACK) {
      const value = response.headers.get(name);
      if (value) passed.set(name, value);
    }
    return new Response(response.body, { status: response.status, headers: passed });
  } catch (error) {
    if (request.signal.aborted) return new Response(null, { status: 499 });
    console.error(`Backend unreachable at ${BACKEND_URL}:`, error);
    return Response.json({ detail: 'The Keel backend is not reachable.' }, { status: 502 });
  }
}

export { forward as GET, forward as POST };
