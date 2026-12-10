import { NextResponse, type NextRequest } from "next/server";

/**
 * UX-only gate: sends signed-out visitors to /login before rendering private areas.
 * Authorization is enforced by the API on every request; this cookie is just a hint.
 */
export function proxy(request: NextRequest) {
  if (!request.cookies.get("logged_in")) {
    const url = request.nextUrl.clone();
    url.pathname = "/login";
    url.search = `?next=${encodeURIComponent(request.nextUrl.pathname + request.nextUrl.search)}`;
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/account/:path*", "/seller/:path*", "/admin/:path*", "/checkout/:path*"],
};
