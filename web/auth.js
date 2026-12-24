// Registration, login and logout with Amazon Cognito.

const { region, clientId } = window.APP_CONFIG;
const STORAGE_KEY = "session";

async function cognito(action, body) {
  const response = await fetch(`https://cognito-idp.${region}.amazonaws.com/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/x-amz-json-1.1",
      "X-Amz-Target": `AWSCognitoIdentityProviderService.${action}`,
    },
    body: JSON.stringify(body),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(result.message || "Could not reach the login service.");
    error.code = (result.__type || "").split("#").pop();
    throw error;
  }
  return result;
}

export function register(name, email, password) {
  return cognito("SignUp", {
    ClientId: clientId,
    Username: email,
    Password: password,
    UserAttributes: [{ Name: "email", Value: email }, { Name: "name", Value: name }],
  });
}

export function confirmRegistration(email, code) {
  return cognito("ConfirmSignUp", { ClientId: clientId, Username: email, ConfirmationCode: code });
}

export function resendCode(email) {
  return cognito("ResendConfirmationCode", { ClientId: clientId, Username: email });
}

export function forgotPassword(email) {
  return cognito("ForgotPassword", { ClientId: clientId, Username: email });
}

export function resetPassword(email, code, password) {
  return cognito("ConfirmForgotPassword", {
    ClientId: clientId, Username: email, ConfirmationCode: code, Password: password,
  });
}

export async function login(email, password) {
  const result = await cognito("InitiateAuth", {
    ClientId: clientId,
    AuthFlow: "USER_PASSWORD_AUTH",
    AuthParameters: { USERNAME: email, PASSWORD: password },
  });
  save(result.AuthenticationResult);
}

export async function logout() {
  const session = load();
  sessionStorage.removeItem(STORAGE_KEY);
  // Also revoke this device's refresh token. The user is logged out here even if this fails.
  if (session) await cognito("RevokeToken", { ClientId: clientId, Token: session.RefreshToken }).catch(() => {});
}

// The business details from the token, or null when nobody is logged in.
export function currentUser() {
  const session = load();
  return session && decode(session.IdToken);
}

// A valid token for the API, renewed when it is about to expire.
export async function idToken() {
  const session = load();
  if (!session) throw new SessionExpired();
  if (decode(session.IdToken).exp * 1000 > Date.now() + 60_000) return session.IdToken;
  try {
    const result = await cognito("InitiateAuth", {
      ClientId: clientId,
      AuthFlow: "REFRESH_TOKEN_AUTH",
      AuthParameters: { REFRESH_TOKEN: session.RefreshToken },
    });
    save({ ...session, ...result.AuthenticationResult });
    return result.AuthenticationResult.IdToken;
  } catch (error) {
    if (error.code !== "NotAuthorizedException") throw error;
    throw new SessionExpired();
  }
}

export class SessionExpired extends Error {
  constructor() {
    super("Your session has expired. Log in again.");
  }
}

function save(tokens) {
  sessionStorage.setItem(STORAGE_KEY, JSON.stringify(tokens));
}

function load() {
  return JSON.parse(sessionStorage.getItem(STORAGE_KEY));
}

function decode(token) {
  const payload = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
  const bytes = Uint8Array.from(atob(payload), (char) => char.charCodeAt(0));
  return JSON.parse(new TextDecoder().decode(bytes));
}
