import * as api from "./api.js";
import * as auth from "./auth.js";

const $ = (selector) => document.querySelector(selector);
const MAX_IMAGE_SIDE = 2000;

const dateFormat = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" });
const priceFormat = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

let orders = [];
let nextToken = null;
let openOrder = null; // the order in the open dialog, or null for a new one
let pendingLogin = null; // email and password while the email is being confirmed
let scanNumber = 0; // tells a late scan result apart from the current one

// ---------- Helpers ----------

function element(tag, properties = {}, ...children) {
  const node = Object.assign(document.createElement(tag), properties);
  node.append(...children);
  return node;
}

let noticeTimer;
function notify(message, failed = false) {
  const notice = $("#notice");
  notice.textContent = message;
  notice.classList.toggle("failed", failed);
  notice.hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { notice.hidden = true; }, 6000);
}

// Runs an action with its button disabled, and shows the error if it fails.
async function run(button, action, showError = (message) => notify(message, true)) {
  button.disabled = true;
  try {
    await action();
  } catch (error) {
    if (error instanceof auth.SessionExpired) {
      await endSession();
      notify(error.message, true);
    } else {
      showError(error instanceof TypeError ? "Could not connect. Check your connection and try again." : error.message);
    }
  } finally {
    button.disabled = false;
  }
}

function onSubmit(form, action) {
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const error = form.querySelector(".error");
    if (error) error.textContent = "";
    const showError = error ? (message) => { error.textContent = message; } : undefined;
    const button = form.querySelector("button:not([type=button])");
    run(button, () => action(Object.fromEntries(new FormData(form))), showError);
  });
}

// ---------- Log in and register ----------

function showAuthForm(id) {
  for (const form of document.querySelectorAll("#auth form")) form.hidden = form.id !== id;
  $(`#${id} input`).focus();
}

function askForCode(email, password) {
  pendingLogin = { email, password };
  $("#confirm-email").textContent = email;
  $("#confirm-form").reset();
  showAuthForm("confirm-form");
}

async function logIn(email, password) {
  try {
    await auth.login(email, password);
  } catch (error) {
    if (error.code !== "UserNotConfirmedException") throw error;
    askForCode(email, password);
    return;
  }
  startSession();
}

for (const button of document.querySelectorAll("[data-show]")) {
  button.addEventListener("click", () => showAuthForm(button.dataset.show));
}

onSubmit($("#login-form"), ({ email, password }) => logIn(email.trim(), password));

onSubmit($("#register-form"), async ({ name, email, password }) => {
  await auth.register(name.trim(), email.trim(), password);
  askForCode(email.trim(), password);
});

onSubmit($("#confirm-form"), async ({ code }) => {
  await auth.confirmRegistration(pendingLogin.email, code.trim());
  await logIn(pendingLogin.email, pendingLogin.password);
});

$("#resend-code").addEventListener("click", (event) => run(event.target, async () => {
  await auth.resendCode(pendingLogin.email);
  notify("A new code is on its way.");
}));

$("#logout").addEventListener("click", (event) => run(event.target, endSession));

function startSession() {
  const user = auth.currentUser();
  pendingLogin = null;
  $("#business-name").textContent = user.name;
  $("#business-email").textContent = user.email;
  $("#auth").hidden = true;
  $("#app").hidden = false;
  run($("#load-more"), () => loadOrders());
  run($("#subscribe"), async () => showSubscription(await api.getSubscription()), (message) => {
    $("#subscription-text").textContent = `Could not check your subscription. ${message}`;
  });
}

async function endSession() {
  await auth.logout();
  // Leave nothing from this business on the page for the next user.
  orders = [];
  nextToken = null;
  renderOrders();
  $("#orders-message").textContent = "";
  $("#report-result").replaceChildren();
  $("#subscription-text").textContent = "Checking your subscription…";
  for (const id of ["subscribe", "check-subscription", "unsubscribe"]) $(`#${id}`).hidden = true;
  for (const dialog of document.querySelectorAll("dialog")) dialog.close();
  for (const form of document.querySelectorAll("form")) form.reset();
  $("#app").hidden = true;
  $("#auth").hidden = false;
  showAuthForm("login-form");
}

// ---------- Orders ----------

async function loadOrders() {
  if (!orders.length) $("#orders-message").textContent = "Loading orders…";
  try {
    const page = await api.listOrders(nextToken);
    orders.push(...page.orders);
    nextToken = page.next_token;
    renderOrders();
  } catch (error) {
    if (!orders.length) $("#orders-message").textContent = "Orders could not be loaded. Reload the page to try again.";
    throw error;
  }
}

function renderOrders() {
  $("#orders").replaceChildren(...orders.map(orderRow));
  $("#orders-message").textContent = orders.length ? "" : "No orders yet. Create your first one with New order.";
  $("#load-more").hidden = !nextToken;
}

function orderRow(order) {
  const edit = element("button", { className: "link", textContent: "Edit", ariaLabel: `Edit order from ${order.customer_name}` });
  const remove = element("button", { className: "link delete", textContent: "Delete", ariaLabel: `Delete order from ${order.customer_name}` });
  edit.addEventListener("click", () => showOrder(order));
  remove.addEventListener("click", () => askToDelete(order));
  return element("tr", {},
    element("td", { className: "customer", textContent: order.customer_name }),
    element("td", { className: "product", textContent: order.product_description }),
    element("td", { className: "number", textContent: priceFormat.format(order.price) }),
    element("td", { className: "date", textContent: formatDate(order.creation_date) }),
    element("td", {}, element("div", { className: "row-actions" }, edit, remove)));
}

const formatDate = (value) => dateFormat.format(new Date(value));

// Opens the form for an existing order, or for a new one when order is null.
function showOrder(order) {
  openOrder = order;
  scanNumber += 1;
  const form = $("#order-form");
  form.reset();
  form.querySelector(".error").textContent = "";
  $("#order-title").textContent = order ? "Order details" : "New order";
  $("#order-save").textContent = order ? "Save changes" : "Create order";
  $("#scan").hidden = Boolean(order);
  $("#scan-status").textContent = "Amazon Textract reads the photo. You check the details before saving.";
  $("#order-facts").replaceChildren();
  if (order) {
    fillOrderForm(order);
    const facts = {
      "Order ID": order.order_id,
      "Created": formatDate(order.creation_date),
      "Last updated": formatDate(order.last_modified_date),
    };
    for (const [name, value] of Object.entries(facts)) {
      $("#order-facts").append(element("dt", { textContent: name }), element("dd", { textContent: value }));
    }
  }
  $("#order-dialog").showModal();
}

function fillOrderForm(fields) {
  const { customer_name, product_description, price } = $("#order-form").elements;
  customer_name.value = fields.customer_name ?? "";
  product_description.value = fields.product_description ?? "";
  price.value = fields.price ?? "";
}

$("#new-order").addEventListener("click", () => showOrder(null));
$("#load-more").addEventListener("click", (event) => run(event.target, loadOrders));

onSubmit($("#find-form"), async ({ order_id }) => {
  showOrder(await api.getOrder(order_id.trim()));
  $("#find-form").reset();
});

onSubmit($("#order-form"), async ({ customer_name, product_description, price }) => {
  const fields = { customer_name, product_description, price: Number(price) };
  // The list is updated from the response, because the index behind the list
  // can be a moment behind the table.
  if (openOrder) {
    const updated = await api.updateOrder(openOrder.order_id, fields);
    orders = orders.map((order) => (order.order_id === updated.order_id ? updated : order));
    notify("Changes saved.");
  } else {
    orders.unshift(await api.createOrder(fields));
    notify("Order created.");
  }
  renderOrders();
  $("#order-dialog").close();
});

function askToDelete(order) {
  openOrder = order;
  $("#delete-form .error").textContent = "";
  $("#delete-text").textContent =
    `${order.customer_name}, ${priceFormat.format(order.price)}. A backup is kept for one month and appears in the deleted orders report.`;
  $("#delete-dialog").showModal();
}

onSubmit($("#delete-form"), async () => {
  const { order_id } = openOrder;
  await api.deleteOrder(order_id);
  orders = orders.filter((order) => order.order_id !== order_id);
  renderOrders();
  $("#delete-dialog").close();
  notify("Order deleted.");
});

for (const button of document.querySelectorAll("[data-close]")) {
  button.addEventListener("click", () => button.closest("dialog").close());
}

// ---------- Fill in an order from a photo ----------

$("#scan-file").addEventListener("change", async (event) => {
  const [file] = event.target.files;
  if (!file) return;
  const thisScan = ++scanNumber;
  const status = $("#scan-status");
  status.textContent = "Reading the photo…";
  await run(event.target, async () => {
    const result = await api.scanOrder(await toJpeg(file));
    if (thisScan !== scanNumber) return; // the form was closed or reopened
    fillOrderForm(result);
    const found = Object.values(result).filter((value) => value !== null).length;
    status.textContent = found
      ? `Filled in ${found} of 3 details. Check them before saving.`
      : "No order details were found. Try a clearer photo, or type them in.";
  }, (message) => {
    if (thisScan === scanNumber) status.textContent = message;
  });
});

// Shrinks the photo, so that it uploads quickly and fits the API's size limit.
async function toJpeg(file) {
  let bitmap;
  try {
    bitmap = await createImageBitmap(file);
  } catch {
    throw new Error("This file is not an image the browser can open. Use a JPEG or PNG photo.");
  }
  const scale = Math.min(1, MAX_IMAGE_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = element("canvas", {
    width: Math.round(bitmap.width * scale),
    height: Math.round(bitmap.height * scale),
  });
  const context = canvas.getContext("2d");
  context.fillStyle = "white"; // behind transparent images
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", 0.85).split(",")[1];
}

// ---------- Deletion emails ----------

function showSubscription({ status, email }) {
  $("#subscription-text").textContent = {
    not_subscribed: `Get an email at ${email} whenever an order is deleted.`,
    pending_confirmation: `Open the email from AWS Notifications sent to ${email} and confirm the subscription. Emails start after that.`,
    subscribed: `Emails go to ${email} whenever an order is deleted.`,
  }[status];
  $("#subscribe").hidden = status !== "not_subscribed";
  $("#check-subscription").hidden = status !== "pending_confirmation";
  $("#unsubscribe").hidden = status === "not_subscribed";
  $("#unsubscribe").textContent = status === "subscribed" ? "Unsubscribe" : "Cancel";
}

$("#subscribe").addEventListener("click", (event) => run(event.target, async () => {
  showSubscription(await api.subscribe());
}));

$("#check-subscription").addEventListener("click", (event) => run(event.target, async () => {
  const subscription = await api.getSubscription();
  showSubscription(subscription);
  if (subscription.status === "pending_confirmation") notify("Not confirmed yet. Use the link in the email first.");
}));

$("#unsubscribe").addEventListener("click", (event) => run(event.target, async () => {
  showSubscription(await api.unsubscribe());
}));

// ---------- Report ----------

$("#create-report").addEventListener("click", (event) => run(event.target, async () => {
  const result = $("#report-result");
  result.textContent = "Creating the report…";
  try {
    const report = await api.createReport();
    const minutes = report.expires_in_seconds / 60;
    result.replaceChildren(
      report.order_count ? `${report.order_count} deleted order${report.order_count === 1 ? "" : "s"}. ` : `${report.message} `,
      element("a", { href: report.download_url, textContent: "Download PDF" }),
      ` (link works for ${minutes} minutes)`);
  } catch (error) {
    result.textContent = "";
    throw error;
  }
}));

// ---------- Start ----------

if (auth.currentUser()) {
  startSession();
} else {
  $("#auth").hidden = false;
}
