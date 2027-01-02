import { useEffect, useState } from "react";
import {
  actions,
  Action,
  collections,
  Data,
  Row,
  Section,
  titles,
  label,
  platform,
} from "../lib/catalog";
import { api } from "../lib/api";
import { display } from "../lib/records";
import { Editor, Edit } from "./Editor";

type Props = {
  section: Section | "overview";
  society: string;
  choices: Row[];
  go: (p: Section) => void;
  reload: () => Promise<void>;
};
const metrics: Section[] = ["buildings", "units", "residents", "vehicles"];
const tips: Partial<Record<Section, string>> = {
  administrators:
    "Create an account, add a membership, then grant the admin role. Keep each returned ID for the next step. The directory is pending a backend listing API.",
  societies:
    "Platform directory across all societies. Suspension affects access for that entire society.",
  floors:
    "Floors are generated when you add a building. Choose its number of levels at creation.",
  vehicles:
    "Active means registered with the society. Gate presence is tracked separately.",
  ownerships:
    "Property shares by owner. A transfer closes the old share the day before the new one starts.",
  leases:
    "Rental agreements between tenant and owner. End dates include the final day of the lease.",
  occupancies: "Who lives in each flat and when. Move-out dates are inclusive.",
  audit:
    "Recorded events for this society. Search by exact action, for example building_created.",
  approvals:
    "Review the submitted evidence before making a decision. Verify documents in the authorized system first.",
};
function available(a: Action, r: Row) {
  if (a === "suspend") return r.status === "ACTIVE";
  if (a === "activate")
    return r.status === "SUSPENDED" || r.status === "INACTIVE";
  if (a === "review")
    return ["SUBMITTED", "RESUBMITTED"].includes(String(r.status));
  if (["approve", "reject", "clarify"].includes(a))
    return r.status === "UNDER_REVIEW";
  if (
    [
      "deactivate",
      "transfer",
      "moveOut",
      "endLease",
      "editLease",
      "updateVehicle",
      "updateOwner",
    ].includes(a)
  )
    return r.status === "ACTIVE";
  return true;
}
export default function Workspace({
  section,
  society,
  choices,
  go,
  reload,
}: Props) {
  const [data, setData] = useState<Data>({}),
    [busy, setBusy] = useState(true),
    [error, setError] = useState(""),
    [message, setMessage] = useState(""),
    [pending, setPending] = useState(false),
    [page, setPage] = useState(0),
    [total, setTotal] = useState(0),
    [query, setQuery] = useState(""),
    [filter, setFilter] = useState(""),
    [revision, setRevision] = useState(0),
    [edit, setEdit] = useState<Edit>(),
    [details, setDetails] = useState<Row>();
  const remote = ["societies", "audit", "approvals"].includes(section);
  const remotePage = remote ? page : 0,
    remoteQuery = remote ? query : "";
  useEffect(() => {
    let active = true;
    const timer = setTimeout(
      async () => {
        setBusy(true);
        setError("");
        setDetails(undefined);
        try {
          const d: Data = {};
          async function fetchRows(k: Section) {
            const list = await api(k, {
              society: society || undefined,
              page: k === section ? remotePage : 0,
              query: k === section ? remoteQuery : "",
            });
            d[k] = list.items;
            if (active && k === section) {
              setTotal(list.total);
              setPending(!!list.pending);
            }
          }
          if (!society && !platform(section))
            throw Error("Select or create a society to continue.");
          if (section === "overview") {
            for (const key of metrics) await fetchRows(key);
            await fetchRows("audit");
          } else {
            if (section !== "floors") await fetchRows(section);
            if (
              !platform(section) &&
              !["audit", "buildings", "types"].includes(section)
            ) {
              await fetchRows("buildings");
              if (["floors", "units"].includes(section)) {
                d.floors = [];
                for (const b of d.buildings)
                  d.floors.push(
                    ...(await api("floors", { society, record: b.building_id }))
                      .items,
                  );
                if (section === "units") await fetchRows("types");
              } else {
                await fetchRows("units");
                if (!["residents", "approvals"].includes(section))
                  await fetchRows("residents");
              }
            }
          }
          if (active) setData(d);
        } catch (e) {
          if (active) setError((e as Error).message);
        } finally {
          if (active) setBusy(false);
        }
      },
      remoteQuery ? 250 : 0,
    );
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [section, society, remotePage, remoteQuery, revision]);
  function refresh() {
    setRevision((x) => x + 1);
    setFilter("");
    setBusy(true);
  }
  async function save(fields: Row) {
    if (!edit || section === "overview") return;
    const r = edit.row;
    const response = await api(edit.key, {
      society: society || undefined,
      fields,
      record: r[collections[section][1]],
      user: r.user_id,
    });
    setEdit(undefined);
    setMessage(
      "Saved. " +
        (response.user_id ? "User ID " + response.user_id + " " : "") +
        (response.membership_id
          ? "Membership ID " + response.membership_id
          : ""),
    );
    if (section === "societies")
      try {
        await reload();
      } catch {
        setMessage("Saved. Reload the browser to update the society switcher.");
      }
    if (edit.key === "account" && response.user_id)
      setEdit({ key: "assign", row: { user_id: response.user_id } });
    if (edit.key === "assign" && response.membership_id)
      setEdit({ key: "grant", row: { membership_id: response.membership_id } });
    setPage(0);
    refresh();
  }
  const title = (
    <div className="bar title">
      <h1>{titles[section]}</h1>
      <button className="ghost" disabled={busy} onClick={refresh}>
        ↻ Refresh
      </button>
    </div>
  );
  if (error)
    return (
      <>
        {title}
        <p role="alert">{error}</p>
      </>
    );
  if (section === "overview") {
    const occupied =
      data.units?.filter((r) => r.occupancy_status === "OCCUPIED").length || 0;
    return (
      <>
        {title}
        {busy ? (
          <p role="status">Loading society…</p>
        ) : (
          <>
            <article className="summary">
              <small>Property overview</small>
              <h2>
                {String(choices.find((c) => c.society_id === society)?.name)}
              </h2>
              <p>
                {occupied} of {data.units?.length} units marked occupied
              </p>
              <progress value={occupied} max={data.units?.length || 1} />
            </article>
            <div className="metrics">
              {metrics.map((k) => (
                <button key={k} onClick={() => go(k)}>
                  {titles[k]} ↗<strong>{data[k]?.length}</strong>
                </button>
              ))}
            </div>
            <section>
              <div className="bar">
                <h2>Recent activity</h2>
                <button className="ghost" onClick={() => go("audit")}>
                  View history →
                </button>
              </div>
              {!data.audit?.length && (
                <p>No visible events for this society yet.</p>
              )}
              {data.audit?.slice(0, 5).map((row) => (
                <div className="bar event" key={String(row.audit_id)}>
                  <b>{display("action", row.action, data)}</b>
                  {display("created_at", row.created_at, data)}
                </div>
              ))}
            </section>
          </>
        )}
      </>
    );
  }
  const [fields, pk] = collections[section];
  const cols = fields.split(" ");
  const rows = (data[section] || []).map((r) =>
    section === "residents" ? { ...(r.person as Row), ...r } : r,
  );
  const matches = rows.filter(
    (r) =>
      (!filter || (r.status ?? r.occupancy_status) === filter) &&
      (remote ||
        cols.some((k) =>
          display(k, r[k], data).toLowerCase().includes(query.toLowerCase()),
        )),
  );
  const count = remote ? total : matches.length;
  const pageRows = remote ? matches : matches.slice(page * 20, page * 20 + 20);
  const states = Array.from(
    new Set(
      rows
        .map((r) => String(r.status ?? r.occupancy_status ?? ""))
        .filter(Boolean),
    ),
  );
  const ops = (Object.keys(actions) as Action[]).filter(
    (k) => actions[k].section === section,
  );
  function buttons(row?: Row) {
    return ops
      .filter((k) => actions[k].row === !!row && (!row || available(k, row)))
      .map((k) => (
        <button
          key={k}
          className={row ? "link" : ""}
          onClick={() => {
            setMessage("");
            setEdit({ key: k, row: row || {} });
          }}
        >
          {actions[k].title}
        </button>
      ));
  }
  return (
    <>
      {title}
      <p>{tips[section]}</p>
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      {pending && section === "approvals" ? (
        <section>
          <h2>Review queue unavailable</h2>
          <p>
            Resident approval endpoints have not been enabled. No requests or
            decisions are simulated.
          </p>
        </section>
      ) : (
        <section>
          <div className="bar">
            {section !== "approvals" && (
              <input
                aria-label="Search records"
                type="search"
                placeholder={
                  section === "audit"
                    ? "Exact action"
                    : "Search " + titles[section].toLowerCase()
                }
                maxLength={80}
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setPage(0);
                  if (remote) setBusy(true);
                }}
              />
            )}
            {!remote && (states.length > 0 || filter) && (
              <select
                aria-label="Filter status"
                value={filter}
                onChange={(e) => {
                  setFilter(e.target.value);
                  setPage(0);
                }}
              >
                <option value="">All statuses</option>
                {states.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            )}
            {!busy && buttons()}
          </div>
          {busy ? (
            <p role="status">Loading records…</p>
          ) : (
            <>
              {!pageRows.length ? (
                <p>
                  {section === "audit"
                    ? "No visible events match this society and action. Try creating a demo building and refresh."
                    : "No records match this view."}
                </p>
              ) : (
                <div className="table" tabIndex={0}>
                  <table>
                    <thead>
                      <tr>
                        {cols.map((k) => (
                          <th key={k}>{label(k)}</th>
                        ))}
                        <th>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {pageRows.map((r) => (
                        <tr key={String(r[pk])}>
                          {cols.map((k) => (
                            <td key={k}>
                              {k.endsWith("status") ? (
                                <span className={"badge " + r[k]}>
                                  {display(k, r[k], data)}
                                </span>
                              ) : (
                                display(k, r[k], data)
                              )}
                            </td>
                          ))}
                          <td>
                            <button
                              className="link"
                              onClick={async () => {
                                if (section !== "approvals") {
                                  setDetails(r);
                                  return;
                                }
                                try {
                                  setDetails(
                                    await api("reviewFile", {
                                      society,
                                      record: r.request_id,
                                    }),
                                  );
                                } catch (e) {
                                  setError((e as Error).message);
                                }
                              }}
                            >
                              Details
                            </button>
                            {buttons(r)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <footer>
                <span>
                  {count} records · Page {page + 1}
                </span>
                <button
                  className="ghost"
                  disabled={!page}
                  onClick={() => setPage(page - 1)}
                >
                  Previous
                </button>
                <button
                  className="ghost"
                  disabled={(page + 1) * 20 >= count}
                  onClick={() => setPage(page + 1)}
                >
                  Next
                </button>
              </footer>
            </>
          )}
        </section>
      )}
      {details && (
        <dialog
          ref={(d) => {
            if (d && !d.open) d.showModal();
          }}
          onCancel={() => setDetails(undefined)}
        >
          <div className="bar">
            <h2>Record details</h2>
            <button onClick={() => setDetails(undefined)}>Close</button>
          </div>
          <dl>
            {Object.entries(details)
              .filter(([k]) => k !== "person")
              .map(([k, v]) => (
                <div key={k}>
                  <dt>{label(k)}</dt>
                  <dd>
                    {typeof v === "object" && v ? (
                      <pre>{JSON.stringify(v, null, 2)}</pre>
                    ) : k.endsWith("_id") ? (
                      String(v ?? "—")
                    ) : (
                      display(k, v, data)
                    )}
                  </dd>
                </div>
              ))}
          </dl>
        </dialog>
      )}
      {edit && (
        <Editor
          key={edit.key}
          edit={edit}
          close={() => setEdit(undefined)}
          save={save}
          data={data}
          societies={choices}
        />
      )}
    </>
  );
}
