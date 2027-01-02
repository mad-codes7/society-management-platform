import type { Data, Row, Section } from "./catalog";
export const refs: Record<string, Section> = {
  building_id: "buildings",
  unit_type_id: "types",
  unit_id: "units",
  floor_id: "floors",
  person_id: "residents",
  owner_person_id: "residents",
  tenant_person_id: "residents",
  receiving_person_id: "residents",
};
export function name(r: Row) {
  return String(
    (r.person as Row)?.full_name || r.full_name || r.name || "Unnamed",
  );
}
export function display(k: string, value: unknown, d: Data): string {
  if (value == null || value === "") return "—";
  const v = String(value);
  if (refs[k]) {
    const fk = refs[k] === "residents" ? "person_id" : k;
    const r = d[refs[k]]?.find((x) => x[fk] === v);
    if (!r) return "Unlinked · " + v.slice(-6);
    if (k === "unit_id")
      return display("building_id", r.building_id, d) + " / " + r.unit_number;
    if (k === "floor_id") return String(r.name || "Level " + r.floor_number);
    return name(r);
  }
  if (k === "actor_user_id") return "Account · " + v.slice(-6);
  if (k === "share_percentage") return Number(v) + "%";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (/^\d{4}-\d\d-\d\d(T|$)/.test(v))
    return new Date(v).toLocaleString(
      "en-IN",
      v.length === 10
        ? { dateStyle: "medium", timeZone: "UTC" }
        : { dateStyle: "medium", timeStyle: "short" },
    );
  if (
    [
      "action",
      "status",
      "occupancy_status",
      "entity_type",
      "resident_type",
      "occupancy_type",
    ].includes(k)
  )
    return v.replaceAll("_", " ").toLowerCase();
  return v;
}
