// Calls to the backend. Every request carries the logged-in user's token.

import { idToken, SessionExpired } from "./auth.js";

async function request(method, path, body) {
  const response = await fetch(window.APP_CONFIG.apiUrl + path, {
    method,
    headers: {
      Authorization: await idToken(),
      ...(body && { "Content-Type": "application/json" }),
    },
    body: body && JSON.stringify(body),
  });
  if (response.status === 401) throw new SessionExpired();
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.message || "The request failed. Please try again.");
  return result;
}

const orderPath = (orderId) => `/orders/${encodeURIComponent(orderId)}`;

export const listOrders = (nextToken) =>
  request("GET", nextToken ? `/orders?next_token=${encodeURIComponent(nextToken)}` : "/orders");
export const getOrder = (orderId) => request("GET", orderPath(orderId));
export const createOrder = (fields) => request("POST", "/orders", fields);
export const updateOrder = (orderId, fields) => request("PATCH", orderPath(orderId), fields);
export const deleteOrder = (orderId) => request("DELETE", orderPath(orderId));

export const getSubscription = () => request("GET", "/subscription");
export const subscribe = () => request("POST", "/subscription");
export const unsubscribe = () => request("DELETE", "/subscription");

export const createReport = () => request("POST", "/reports");
export const scanOrder = (image) => request("POST", "/scans", { image });
