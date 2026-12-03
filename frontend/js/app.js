import { api, logout, refreshAccessToken } from "./api.js";

const $ = (id) => document.getElementById(id);
const toLogin = () => location.replace("/");

// A copy of the server's field rules, used ONLY to decide which inputs to show.
const ADMIN_FIELDS = ["full_name", "phone", "job_title", "department_id", "is_active"];
const MANAGER_FIELDS = ["phone", "job_title"];
let editing = null; // { user, fields, me } while the dialog is open

function editableFields(me) {
  if (me.permissions.includes("users:update:all")) return ADMIN_FIELDS;
  if (me.permissions.includes("users:update:dept")) return MANAGER_FIELDS;
  return [];
}

async function main() {
  // Memory is empty on every page load: trade the session cookie for a fresh access token.
  if (!(await refreshAccessToken())) return toLogin();

  const res = await api("/api/me");
  if (!res.ok) return toLogin();
  const me = await res.json();

  $("who").textContent = `${me.full_name} · ${me.roles.join(", ")}`;
  renderProfile(me);
  const canListUsers = me.permissions.some((p) => p === "users:read:all" || p === "users:read:dept");
  if (canListUsers) await loadUsers(me);
  $("page").hidden = false; // show the page only once we know who is logged in
}

$("logout").addEventListener("click", async () => {
  await logout();
  toLogin();
});

main();

function renderProfile(me) {
  const rows = [
    ["Email", me.email],
    ["Phone", me.phone ?? "—"],
    ["Job title", me.job_title ?? "—"],
    ["Department", me.department_id ?? "—"],
    ["Permissions", me.permissions.join(", ")],
  ];
  $("profile").replaceChildren(...rows.flatMap(([label, value]) => [el("dt", label), el("dd", value)]));
}

function el(tag, text) {
  const node = document.createElement(tag);
  node.textContent = String(text); // text only: never read as HTML
  return node;
}

async function loadUsers(me) {
  const res = await api("/api/users");
  if (res.status === 401) return toLogin();
  if (!res.ok) return; // e.g. 403 if your permissions changed since the page loaded
  const users = await res.json();

  $("users-scope").textContent = me.permissions.includes("users:read:all") ? "Everyone" : "Your department";
  const fields = editableFields(me);
  $("users-body").replaceChildren(...users.map((u) => {
    const tr = row(u.full_name, u.email, u.job_title ?? "—", u.department_id ?? "—",
                   u.is_active ? "Active" : "Deactivated");
    const actions = document.createElement("td");
    if (fields.length && u.id !== me.id) actions.append(button("Edit", () => openEditor(u, fields, me)));
    tr.append(actions);
    return tr;
  }));
  $("users-card").hidden = false;
}

function row(...cells) {
  const tr = document.createElement("tr");
  tr.replaceChildren(...cells.map((text) => el("td", text)));
  return tr;
}

function openEditor(user, fields, me) {
  editing = { user, fields, me };
  const form = $("edit-form");
  $("edit-name").textContent = user.full_name;
  for (const label of form.querySelectorAll("[data-field]")) {
    label.hidden = !fields.includes(label.dataset.field); // show only what this role may change
  }
  form.full_name.value = user.full_name;
  form.phone.value = user.phone ?? "";
  form.job_title.value = user.job_title ?? "";
  form.department_id.value = user.department_id ?? "";
  form.is_active.checked = user.is_active;
  $("edit-error").hidden = true;
  $("edit-dialog").showModal();
}

function button(text, onClick) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "small";
  b.textContent = text;
  b.addEventListener("click", onClick);
  return b;
}

$("edit-cancel").addEventListener("click", () => $("edit-dialog").close());

$("edit-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const { user, fields, me } = editing;
  const changes = collectChanges(event.target, user, fields);
  if (Object.keys(changes).length === 0) return $("edit-dialog").close(); // nothing changed

  const res = await api(`/api/users/${user.id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(changes),
  });
  if (res.status === 401) return toLogin();
  if (!res.ok) return showEditError(await res.json().catch(() => ({})));
  $("edit-dialog").close();
  await loadUsers(me); // reload from the server: it is the source of truth
});

function collectChanges(form, user, fields) {
  const values = {
    full_name: form.full_name.value.trim(),
    phone: form.phone.value.trim() || null,          // empty box → null (clears the value)
    job_title: form.job_title.value.trim() || null,
    department_id: form.department_id.value ? Number(form.department_id.value) : null,
    is_active: form.is_active.checked,
  };
  // PATCH: send only allowed fields whose value actually changed.
  return Object.fromEntries(fields.filter((f) => values[f] !== user[f]).map((f) => [f, values[f]]));
}

function showEditError(data) {
  const detail = data.detail;
  $("edit-error").textContent = Array.isArray(detail)
    ? detail.map((e) => e.msg).join("; ")            // 422: a list of field errors
    : detail ?? "Could not save. Please try again."; // 400/403/404: one message
  $("edit-error").hidden = false;
}
