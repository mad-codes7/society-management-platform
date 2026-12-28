import { test } from "node:test";
import assert from "node:assert/strict";
import { validate, payload, actions } from "../lib/catalog.ts";
import { display } from "../lib/records.ts";
test("reject negative share, invalid dates and identical parties", () => {
  assert.throws(() => validate("share_percentage", { share_percentage: "-1" }));
  assert.throws(() =>
    validate(
      "move_out_date",
      { move_out_date: "2026-01-01" },
      { move_in_date: "2026-01-03" },
    ),
  );
  assert.throws(() => validate("lease_end", { lease_end: "2026-02-30" }));
  assert.throws(() =>
    validate("", {}, { owner_person_id: "x", tenant_person_id: "x" }),
  );
});
test("whitelist writes and bind selected society", () => {
  assert.deepEqual(
    payload(
      "building",
      validate(actions.building.fields, {
        name: " West ",
        total_floors: "3",
        society_id: "foreign",
        status: "x",
      }),
      "local",
    ),
    { name: "West", total_floors: 3, society_id: "local" },
  );
});
test("show flat and resident labels", () => {
  const data = {
    buildings: [{ building_id: "b", name: "West" }],
    units: [{ building_id: "b", unit_number: "101", unit_id: "u" }],
    residents: [{ person_id: "p", person: { full_name: "Demo Owner" } }],
  };
  assert.equal(display("unit_id", "u", data), "West / 101");
  assert.equal(display("owner_person_id", "p", data), "Demo Owner");
});
test("reject missing foreign keys and invalid floor count", () => {
  assert.throws(() => validate(actions.unit.fields, { unit_number: "101" }));
  assert.throws(() =>
    validate(actions.building.fields, { name: "X", total_floors: "201" }),
  );
});
test("approval version is required", () =>
  assert.throws(() =>
    validate(actions.reject.fields, { reason: "missing proof" }),
  ));
test("transfer validates independent payload and existing ownership", () => {
  const transfer = {
    transfer_date: "2026-04-02",
    receiving_person_id: "04100000-0000-4000-8000-000000000002",
  };
  assert.deepEqual(validate(actions.transfer.fields, transfer), transfer);
  assert.throws(() =>
    validate(actions.transfer.fields, transfer, { start_date: "2026-04-02" }),
  );
});
