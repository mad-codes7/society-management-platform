import { z } from "zod";
export type Row = Record<string, unknown>;
export type Data = Record<string, Row[]>;
export type Identity = {
  email: string;
  platform: boolean;
  choices: { society_id: string; name: string }[];
};
export const id = z
  .string()
  .regex(
    /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i,
    "Choose a valid record",
  );
export const collections = {
  societies: [
    "name registration_no address contact_email status",
    "society_id",
    "societies",
  ],
  administrators: ["email name status is_active", "membership_id", ""],
  buildings: [
    "name code building_type total_floors status",
    "building_id",
    "properties/societies/S/buildings",
  ],
  floors: [
    "building_id floor_number name",
    "floor_id",
    "properties/buildings/I/floors",
  ],
  types: [
    "name description default_area area_unit is_active",
    "unit_type_id",
    "properties/societies/S/unit-types",
  ],
  units: [
    "unit_number building_id floor_id unit_type_id occupancy_status",
    "unit_id",
    "properties/societies/S/units",
  ],
  residents: [
    "full_name unit_id resident_type email mobile status",
    "resident_id",
    "residents/societies/S",
  ],
  vehicles: [
    "registration_number person_id unit_id vehicle_type make_model colour status",
    "vehicle_id",
    "vehicles/societies/S",
  ],
  ownerships: [
    "person_id unit_id ownership_type share_percentage start_date end_date status",
    "ownership_id",
    "ownerships/societies/S",
  ],
  leases: [
    "tenant_person_id owner_person_id unit_id lease_start lease_end status",
    "lease_id",
    "leases/societies/S",
  ],
  occupancies: [
    "person_id unit_id occupancy_type move_in_date move_out_date status",
    "occupancy_id",
    "occupancies/societies/S",
  ],
  approvals: [
    "applicant_name unit_id request_type submission_version status",
    "request_id",
    "approvals/societies/S",
  ],
  audit: [
    "created_at action entity_type actor_user_id",
    "audit_id",
    "audit-logs?society_id=S",
  ],
} as const;
export type Section = keyof typeof collections;
export const sections = Object.keys(collections) as Section[];
export const titles: Record<Section | "overview", string> = {
  overview: "Overview",
  societies: "Societies",
  administrators: "Administrators",
  buildings: "Buildings",
  floors: "Floors",
  types: "Unit types",
  units: "Units",
  residents: "Residents",
  vehicles: "Vehicles",
  ownerships: "Ownerships",
  leases: "Leases",
  occupancies: "Occupancies",
  approvals: "Approvals",
  audit: "Audit history",
};
export const platform = (s: string) =>
  ["societies", "administrators"].includes(s);
export const labels: Record<string, string> = {
  person_id: "Person",
  tenant_person_id: "Tenant",
  owner_person_id: "Owner",
  receiving_person_id: "New owner",
  unit_id: "Flat",
  building_id: "Building",
  floor_id: "Floor",
  unit_type_id: "Unit type",
  share_percentage: "Share (%)",
  actor_user_id: "Actor",
  is_active: "Account active",
  initial_password: "Initial password (12+ characters)",
  user_id: "Existing user UUID",
  membership_id: "Membership UUID",
  assignment: "Society",
  name: "Name",
};
export function label(k: string) {
  return (
    labels[k] || k.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase())
  );
}
export const options: Record<string, string[]> = {
  resident_type: ["OWNER", "TENANT", "FAMILY"],
  occupancy_type: ["OWNER", "TENANT", "FAMILY"],
  status: ["ACTIVE", "INACTIVE"],
  is_active: ["true", "false"],
};
const str = (max: number) => z.string().trim().min(1).max(max);
const date = z.iso.date();
const schemas: Record<string, z.ZodType> = {
  email: z.email().max(150),
  contact_email: z.email(),
  initial_password: z.string().min(12).max(1024),
  total_floors: z.coerce.number().int().min(1).max(200),
  share_percentage: z.coerce.number().positive().max(100).multipleOf(0.01),
  area: z.coerce.number().positive(),
  default_area: z.coerce.number().positive(),
  submission_version: z.coerce.number().int().positive(),
  is_active: z.enum(["true", "false"]).transform((v) => v === "true"),
  phone: str(20),
  contact_phone: str(20),
  unit_number: str(30),
  registration_number: str(30),
  vehicle_type: str(30),
  colour: str(40),
  ownership_type: str(30),
  building_type: str(30),
  code: str(30),
  description: str(200),
  area_unit: str(20),
  address: str(500),
  remarks: str(500),
  reason: str(500),
};
export const isDate = (k: string) =>
  k.endsWith("_date") || k.startsWith("lease_");
export function validate(fields: string, values: Row, original: Row = {}) {
  const out: Row = {};
  for (const spec of fields.split(" ").filter(Boolean)) {
    const k = spec.replace("?", ""),
      v = values[k];
    if (spec.endsWith("?") && (v === "" || v == null)) continue;
    const schema =
      schemas[k] ??
      (k.endsWith("_id") || k === "assignment"
        ? id
        : isDate(k)
          ? date
          : options[k]
            ? z.enum(options[k])
            : str(100));
    const parsed = schema.safeParse(v);
    if (!parsed.success)
      throw Error(label(k) + " — " + parsed.error.issues[0].message);
    out[k] = parsed.data;
  }
  const data = { ...original, ...out };
  for (const [start, end] of [
    ["lease_start", "lease_end"],
    ["start_date", "end_date"],
    ["move_in_date", "move_out_date"],
  ])
    if (data[start] && data[end] && String(data[start]) > String(data[end]))
      throw Error("End date must be on or after the start date.");
  if (
    data.transfer_date &&
    data.start_date &&
    String(data.transfer_date) <= String(data.start_date)
  )
    throw Error("Transfer must follow the start date.");
  if (data.owner_person_id && data.owner_person_id === data.tenant_person_id)
    throw Error("Choose different parties.");
  if (fields === actions.type.fields && String(out.name).length > 50)
    throw Error("Unit type name must be at most 50 characters.");
  if (fields === actions.editLease.fields && !Object.keys(out).length)
    throw Error("Choose an owner or end date.");
  if ("registration_number" in out && !out.unit_id && !out.person_id)
    throw Error("Select a flat or a person.");
  return out;
}
type Operation = {
  section: Section;
  title: string;
  path: string;
  fields: string;
  method: "POST" | "PATCH" | "DELETE";
  row: boolean;
};
const op = (
  section: Section,
  title: string,
  path: string,
  fields = "",
  method: Operation["method"] = "POST",
  row = path.includes("/I"),
): Operation => ({ section, title, path, fields, method, row });
const society = "name registration_no? address? contact_phone? contact_email?";
const vehicle =
  "registration_number vehicle_type person_id? unit_id? make_model? colour?";
export const actions = {
  createSociety: op("societies", "Add society", "societies", society),
  editSociety: op("societies", "Edit", "societies/I", society, "PATCH"),
  suspend: op("societies", "Suspend", "societies/I/suspend", "", "PATCH"),
  activate: op("societies", "Activate", "societies/I/activate", "", "PATCH"),
  account: op(
    "administrators",
    "Create account",
    "auth/society-admins",
    "first_name last_name email phone? initial_password",
  ),
  assign: op(
    "administrators",
    "Add membership",
    "auth/users/U/memberships",
    "user_id assignment",
  ),
  grant: op(
    "administrators",
    "Grant admin role",
    "rbac/memberships/M/roles/R",
    "membership_id",
  ),
  changeAdmin: op(
    "administrators",
    "Edit account",
    "auth/users/U",
    "email first_name? last_name? phone? is_active",
    "PATCH",
    true,
  ),
  membership: op(
    "administrators",
    "Change membership",
    "auth/memberships/I",
    "status",
    "PATCH",
  ),
  revoke: op(
    "administrators",
    "Remove admin role",
    "rbac/memberships/I/roles/R",
    "",
    "DELETE",
  ),
  building: op(
    "buildings",
    "Add building",
    "properties/buildings",
    "name code? building_type? total_floors",
  ),
  type: op(
    "types",
    "Add unit type",
    "properties/unit-types",
    "name description? default_area? area_unit?",
  ),
  unit: op(
    "units",
    "Add flat",
    "properties/units",
    "building_id floor_id unit_number unit_type_id? area?",
  ),
  unitType: op(
    "units",
    "Change type",
    "properties/units/I",
    "unit_type_id",
    "PATCH",
  ),
  resident: op(
    "residents",
    "Register resident",
    "residents",
    "unit_id first_name last_name email? phone? resident_type move_in_date",
  ),
  vehicle: op("vehicles", "Register vehicle", collections.vehicles[2], vehicle),
  updateVehicle: op(
    "vehicles",
    "Edit",
    collections.vehicles[2] + "/I",
    vehicle,
    "PATCH",
  ),
  deactivate: op(
    "vehicles",
    "Deactivate",
    collections.vehicles[2] + "/I/deactivate",
  ),
  ownership: op(
    "ownerships",
    "Record ownership",
    collections.ownerships[2],
    "unit_id person_id ownership_type? share_percentage start_date end_date?",
  ),
  updateOwner: op(
    "ownerships",
    "Edit",
    collections.ownerships[2] + "/I",
    "ownership_type? share_percentage end_date?",
    "PATCH",
  ),
  transfer: op(
    "ownerships",
    "Transfer",
    collections.ownerships[2] + "/I/transfer",
    "receiving_person_id transfer_date",
  ),
  lease: op(
    "leases",
    "Add lease",
    collections.leases[2],
    "unit_id tenant_person_id owner_person_id? lease_start lease_end?",
  ),
  editLease: op(
    "leases",
    "Edit",
    collections.leases[2] + "/I",
    "owner_person_id? lease_end?",
    "PATCH",
  ),
  endLease: op(
    "leases",
    "End lease",
    collections.leases[2] + "/I/end",
    "lease_end",
  ),
  moveIn: op(
    "occupancies",
    "Move in",
    collections.occupancies[2],
    "unit_id person_id occupancy_type move_in_date",
  ),
  moveOut: op(
    "occupancies",
    "Move out",
    collections.occupancies[2] + "/I/check-out",
    "move_out_date",
  ),
  review: op(
    "approvals",
    "Start review",
    "approvals/I/review",
    "submission_version",
  ),
  approve: op(
    "approvals",
    "Approve",
    "approvals/I/approve",
    "submission_version remarks?",
  ),
  reject: op(
    "approvals",
    "Reject",
    "approvals/I/reject",
    "submission_version reason",
  ),
  clarify: op(
    "approvals",
    "Request correction",
    "approvals/I/clarification",
    "submission_version reason requested_corrections",
  ),
} satisfies Record<string, Operation>;
export type Action = keyof typeof actions;
export function payload(a: Action, d: Row, s: string) {
  const body = { ...d };
  if (["building", "type", "unit", "resident"].includes(a)) body.society_id = s;
  if (a === "resident") {
    body.person = {};
    for (const k of ["first_name", "last_name", "email", "phone"]) {
      (body.person as Row)[k] = body[k];
      delete body[k];
    }
  }
  if (a === "assign") return { society_id: d.assignment };
  if (a === "grant") return {};
  if (a === "clarify")
    body.requested_corrections = String(d.requested_corrections)
      .split(",")
      .map((x) => x.trim())
      .filter(Boolean);
  return body;
}
