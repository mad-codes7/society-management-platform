"use client";
import { useState, useEffect, FormEvent } from "react";
import { api, ApiError } from "../lib/api";
import {
  Identity,
  Section,
  sections,
  platform,
  titles,
  Row,
} from "../lib/catalog";
import Workspace from "../components/Workspace";
import Operations from "../components/Operations";
const pages = [...sections, "approvals", "gates"] as const;
type Page = typeof pages[number] | "overview";
function readRoute(): Page {
  const page = location.pathname.split("/")[2] as Section;
  return (pages as readonly string[]).includes(page) ? page : "overview";
}
function Brand() {
  return (
    <div className="brand">
      <b>▥</b> Society <span>ADMIN</span>
    </div>
  );
}
export default function Portal() {
  const [me, setMe] = useState<Identity>(),
    [busy, setBusy] = useState(true),
    [error, setError] = useState(""),
    [choices, setChoices] = useState<Row[]>([]),
    [society, setSociety] = useState(""),
    [page, setPage] = useState<Page>("overview");
  function clear(message = "") {
    setMe(undefined);
    setChoices([]);
    setSociety("");
    setPage("overview");
    setError(message);
    history.replaceState(null, "", "/");
  }
  async function refresh(who: Identity, selected = "") {
    let list: Row[] = who.choices;
    if (who.platform) {
      list = [];
      for (let p = 0; ; p++) {
        const batch = await api("societies", { page: p });
        list.push(...batch.items);
        if (!batch.items.length || list.length >= batch.total) break;
      }
    }
    setChoices(list);
    setSociety(
      list.some((x) => x.society_id === selected)
        ? selected
        : String(list[0]?.society_id || ""),
    );
  }
  async function enter(who: Identity) {
    await refresh(who);
    setMe(who);
    setError("");
    const target = readRoute();
    setPage(!who.platform && platform(target) ? "overview" : target);
  }
  useEffect(() => {
    let live = true;
    const expired = () => {
      clear("Your session ended. Sign in again.");
    };
    const back = () => setPage(readRoute());
    window.addEventListener("session-ended", expired);
    window.addEventListener("popstate", back);
    api("me")
      .then((x) => (live ? enter(x) : undefined))
      .catch((e) => {
        if (live && e.status !== 401) clear(e.message);
      })
      .finally(() => {
        if (live) setBusy(false);
      });
    return () => {
      live = false;
      window.removeEventListener("session-ended", expired);
      window.removeEventListener("popstate", back);
    };
  }, []);
  useEffect(() => {
    if (!me) return;
    const check = () =>
      api("me")
        .then((x) => {
          if (
            x.email !== me.email ||
            x.platform !== me.platform ||
            JSON.stringify(x.choices) !== JSON.stringify(me.choices)
          )
            location.reload();
        })
        .catch((e) => {
          if (e instanceof ApiError && [401, 403].includes(e.status))
            clear(e.message);
        });
    const timer = setInterval(check, 60000);
    window.addEventListener("focus", check);
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", check);
    };
  }, [me]);
  const current = me && !me.platform && platform(page) ? "overview" : page;
  function url(p: Page) {
    return "/" + (platform(p) ? "platform" : "society") + "/" + p;
  }
  useEffect(() => {
    if (me) history.replaceState(null, "", url(current));
  }, [current, me]);
  function go(p: Page) {
    history.pushState(null, "", url(p));
    setPage(p);
  }
  async function login(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const input = Object.fromEntries(new FormData(e.currentTarget));
    setBusy(true);
    setError("");
    try {
      await enter(await api("login", input));
    } catch (e) {
      clear((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function logout() {
    try {
      const v = await api("logout");
      clear(v.revoked ? "" : "Signed out locally. Remote revocation failed.");
    } catch {
      clear(
        "Unable to verify logout. Reconnect and retry before leaving this device.",
      );
    }
  }
  if (!me)
    return (
      <main className="login">
        <article>
          <Brand />
          <h1>
            Community
            <br />
            operations.
          </h1>
          <p>Properties, people and access in one place.</p>
        </article>
        <form onSubmit={login}>
          <small>ADMINISTRATION</small>
          <h2>Sign in</h2>
          <label>
            Email
            <input name="email" type="email" autoComplete="username" required />
          </label>
          <label>
            Password
            <input
              name="password"
              type="password"
              autoComplete="current-password"
              required
            />
          </label>
          {error && <p role="alert">{error}</p>}
          <button disabled={busy}>{busy ? "Please wait…" : "Sign in →"}</button>
        </form>
      </main>
    );
  return (
    <div className="shell">
      <aside>
        <Brand />
        <nav>
          {(["overview", ...pages] as Page[])
            .filter((x) => me.platform || !platform(x))
            .map((p) => (
              <div key={p}>
                {["societies", "buildings", "residents", "approvals"].includes(
                  p,
                ) && (
                  <small>
                    {
                      {
                        societies: "Platform",
                        buildings: "Property",
                        residents: "Community",
                        approvals: "Review",
                      }[
                        p as
                          "societies" | "buildings" | "residents" | "approvals"
                      ]
                    }
                  </small>
                )}
                <a
                  href={url(p)}
                  aria-current={current === p ? "page" : undefined}
                  onClick={(e) => {
                    if (!e.ctrlKey && !e.metaKey) {
                      e.preventDefault();
                      go(p);
                    }
                  }}
                >
                  {p==="approvals"?"Resident approvals":p==="gates"?"Gates & guards":titles[p]}
                </a>
              </div>
            ))}
        </nav>
      </aside>
      <main>
        <header>
          <div>
            <small>
              {me.platform ? "Platform administrator" : "Society administrator"}
            </small>
            <div>{me.email}</div>
          </div>
          <select
            aria-label="Society"
            value={society}
            onChange={(e) => setSociety(e.target.value)}
          >
            {choices.map((c) => (
              <option key={String(c.society_id)} value={String(c.society_id)}>
                {String(c.name)}
              </option>
            ))}
          </select>
          <button className="ghost" onClick={logout}>
            Sign out
          </button>
        </header>
        {current==="approvals" || current==="gates" ?
          <Operations key={current+society} section={current} society={society} who={me} /> :
        <Workspace
          key={current + society}
          section={current}
          society={society}
          choices={choices}
          go={go}
          reload={() => refresh(me, society)}
        />}
      </main>
    </div>
  );
}
