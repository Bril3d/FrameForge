import { betterAuth } from "better-auth";
import { nextCookies } from "better-auth/next-js";
import { jwt } from "better-auth/plugins";
import { Pool } from "pg";

function resolvePostgresConnectionString(): string {
  const explicit = process.env.AUTH_DATABASE_URL?.trim();
  if (explicit) {
    return explicit;
  }
  const fallback =
    process.env.DATABASE_URL?.trim() ??
    "postgresql://frameforge:frameforge_dev_password@127.0.0.1:5433/frameforge";
  return fallback.replace("postgresql+asyncpg://", "postgresql://");
}

const authBaseUrl = process.env.BETTER_AUTH_URL ?? "http://127.0.0.1:3000";
const jwtIssuer = process.env.AUTH_ISSUER ?? authBaseUrl;
const jwtAudience = process.env.AUTH_AUDIENCE ?? "frameforge-api";

function resolveTrustedOrigins(): string[] {
  const configured = (process.env.APP_ORIGINS ?? "")
    .split(",")
    .map((origin) => origin.trim())
    .filter(Boolean);
  const devDefaults =
    process.env.NODE_ENV === "production"
      ? []
      : ["http://127.0.0.1:3000", "http://localhost:3000"];
  return Array.from(new Set([authBaseUrl, ...configured, ...devDefaults]));
}

export const auth = betterAuth({
  appName: "FrameForge AI",
  baseURL: authBaseUrl,
  secret: process.env.BETTER_AUTH_SECRET,
  trustedOrigins: resolveTrustedOrigins(),
  database: new Pool({
    connectionString: resolvePostgresConnectionString(),
  }),
  emailAndPassword: {
    enabled: true,
  },
  session: {
    cookieCache: {
      enabled: false,
    },
  },
  advanced: {
    useSecureCookies: process.env.NODE_ENV === "production",
    crossSubDomainCookies: {
      enabled: false,
    },
    defaultCookieAttributes: {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/",
    },
  },
  plugins: [
    jwt({
      jwt: {
        issuer: jwtIssuer,
        audience: jwtAudience,
        expirationTime: "15m",
        definePayload: ({ user, session }) => ({
          sub: user.id,
          email: user.email,
          name: user.name,
          sid: session.id,
          scope: "projects:read projects:write",
        }),
      },
    }),
    nextCookies(),
  ],
});
