import type { SignInProvider } from "./api";

/** Ends the IAP session. Google then asks which account to use. The Google account itself
 *  stays signed in, because it also belongs to Gmail and other apps. */
export const LEAVE_IAP_URL = "/?gcp-iap-mode=CLEAR_LOGIN_COOKIE";

const ATTEMPT_KEY = "tride-automatic-sign-in";
const RETRY_AFTER_MS = 30_000;

/**
 * Behind Google's Identity-Aware Proxy (IAP) the person is already signed in with Google, so
 * the login page continues by itself. Not after an error or a sign-out, and not twice in a
 * row, because a browser that refuses the session cookie would reload forever.
 */
export function automaticProvider(
  providers: SignInProvider[],
  { error, signedOut, lastAttempt, now }: {
    error: string | null;
    signedOut: boolean;
    lastAttempt: number;
    now: number;
  },
): SignInProvider | null {
  if (error || signedOut || now - lastAttempt < RETRY_AFTER_MS) return null;
  return providers.find((provider) => provider.id === "iap") ?? null;
}

export function lastSignInAttempt(): number {
  try {
    return Number(sessionStorage.getItem(ATTEMPT_KEY)) || 0;
  } catch {
    // Without storage a loop cannot be noticed, so leave the click to the person.
    return Date.now();
  }
}

export function forgetSignInAttempt(): void {
  try {
    sessionStorage.removeItem(ATTEMPT_KEY);
  } catch {
    // Nothing was remembered.
  }
}

export function rememberSignInAttempt(): void {
  sessionStorage.setItem(ATTEMPT_KEY, String(Date.now()));
}
