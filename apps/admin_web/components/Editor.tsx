import { useState, useEffect, useRef, FormEvent } from "react";
import {
  Action,
  actions,
  Data,
  Row,
  validate,
  label,
  options,
  isDate,
} from "../lib/catalog";
import { display, refs } from "../lib/records";
import { api } from "../lib/api";
export type Edit = { key: Action; row: Row };
export function Editor({
  edit,
  close,
  save,
  data,
  societies,
}: {
  edit: Edit;
  close: () => void;
  save: (values: Row) => Promise<void>;
  data: Data;
  societies: Row[];
}) {
  const { key, row } = edit,
    op = actions[key];
  const dialog = useRef<HTMLDialogElement>(null);
  const [error, setError] = useState(""),
    [saving, setSaving] = useState(false),
    [building, setBuilding] = useState(""),
    [floors, setFloors] = useState<Row[]>([]);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  useEffect(() => {
    let live = true;
    if (building)
      api("floors", {
        society: data.buildings.find((b) => b.building_id === building)
          ?.society_id,
        record: building,
      })
        .then((x) => {
          if (live) setFloors(x.items);
        })
        .catch((e) => {
          if (live) setError(e.message);
        });
    return () => {
      live = false;
    };
  }, [building, data]);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (saving) return;
    const fields = Object.fromEntries(new FormData(e.currentTarget));
    try {
      validate(op.fields, fields, row);
      setSaving(true);
      await save(fields);
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  }
  return (
    <dialog
      ref={dialog}
      onCancel={(e) => {
        e.preventDefault();
        if (!saving) close();
      }}
    >
      <form onSubmit={submit}>
        <div className="bar">
          <h2>{op.title}</h2>
          <button
            className="ghost"
            type="button"
            disabled={saving}
            onClick={close}
          >
            Cancel
          </button>
        </div>
        <p>
          {String(
            row.name ||
              row.registration_number ||
              row.email ||
              row.applicant_name ||
              display("unit_id", row.unit_id, data),
          ).replace(/^—$/, "")}{" "}
          {row.person_id ? display("person_id", row.person_id, data) : ""}
        </p>
        {key === "building" && (
          <p>The backend creates one floor per level, starting at 1.</p>
        )}
        {key === "resident" && (
          <p>
            This creates a new person and occupancy. It does not approve app
            access.
          </p>
        )}
        {key === "changeAdmin" && (
          <p>Account changes apply across societies.</p>
        )}
        {key === "grant" && (
          <p>
            Verify the membership ID before granting administrative privileges.
          </p>
        )}
        {!op.fields && <p>Confirm this change to the selected record.</p>}
        <div className="grid">
          {op.fields
            .split(" ")
            .filter(Boolean)
            .map((spec) => {
              const k = spec.replace("?", ""),
                required = !spec.endsWith("?"),
                ref = refs[k];
              const value = String(row[k] ?? "");
              const choices =
                options[k]?.map((x) => [x, x]) ??
                (k === "assignment"
                  ? societies
                      .filter((x) => x.status === "ACTIVE")
                      .map((x) => [String(x.society_id), String(x.name)])
                  : ref
                    ? (k === "floor_id" ? floors : data[ref] || []).map((r) => {
                        const id = String(
                          r[ref === "residents" ? "person_id" : k],
                        );
                        return [
                          id,
                          display(k, id, { ...data, floors }) +
                            (ref === "residents"
                              ? " · " + display("unit_id", r.unit_id, data)
                              : ""),
                        ];
                      })
                    : null);
              return (
                <label key={k}>
                  {label(k)}
                  {required ? " *" : ""}
                  {choices ? (
                    <select
                      required={required}
                      name={k}
                      key={k === "floor_id" ? building : k}
                      defaultValue={value}
                      onChange={(e) => {
                        if (k === "building_id") {
                          setFloors([]);
                          setBuilding(e.target.value);
                        }
                      }}
                    >
                      <option value="">Select…</option>
                      {choices.map(([v, l], i) => (
                        <option key={v + i} value={v}>
                          {l}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      name={k}
                      required={required}
                      defaultValue={value}
                      readOnly={k === "submission_version"}
                      autoComplete={
                        k === "initial_password" ? "new-password" : "off"
                      }
                      type={
                        isDate(k)
                          ? "date"
                          : k.includes("email")
                            ? "email"
                            : k === "initial_password"
                              ? "password"
                              : [
                                    "total_floors",
                                    "area",
                                    "default_area",
                                    "share_percentage",
                                  ].includes(k)
                                ? "number"
                                : "text"
                      }
                      step={k === "total_floors" ? 1 : "any"}
                    />
                  )}
                </label>
              );
            })}
        </div>
        {error && <p role="alert">{error}</p>}
        <button disabled={saving}>
          {saving ? "Saving…" : "Confirm " + op.title.toLowerCase()}
        </button>
      </form>
    </dialog>
  );
}
