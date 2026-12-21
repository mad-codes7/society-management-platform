part of 'auth_api.dart';

typedef OwnResidence = ({
  String id,
  String name,
  String unit,
  String type,
  bool primary,
  String? email,
  String? mobile,
});
typedef HouseholdItem = ({String title, String detail, String? tag});

enum Section {
  family('Family members', 'family-members'),
  contacts('Emergency contacts', 'emergency-contacts'),
  vehicles('Registered vehicles', 'vehicles'),
  ownerships('Ownership', 'ownerships'),
  leases('Leases', 'leases'),
  occupancies('Occupancy history', 'occupancies');

  const Section(this.title, this.path);
  final String title, path;
}

class SocietyHome {
  const SocietyHome._(
    this.membership,
    this.records, {
    this.units = const {},
    this.items = const {},
    this.errors = const {},
  });
  final Membership membership;
  final List<OwnResidence> records;
  final Map<String, String> units;
  final Map<Section, List<HouseholdItem>> items;
  final Map<Section, String> errors;
  String unitLabel(String id) => units[id] ?? 'Unit number unavailable';
}

extension _HouseholdReader on AuthApi {
  Future<SocietyHome> _household(
    Membership membership,
    List<OwnResidence> records,
    String person,
  ) async {
    if (records.isEmpty) return SocietyHome._(membership, records);
    final society = membership.society;
    final units = <String, String>{};
    final items = <Section, List<HouseholdItem>>{};
    final errors = <Section, String>{};
    // Keep only unit labels relevant to the resident's own records in the snapshot.
    final labels = <String, String>{};
    var disconnected = false;
    Future<List<Map<String, dynamic>>> rows(String path) async {
      final data = await _read(path);
      if (data is! List || data.any((r) => r is! Map<String, dynamic>)) {
        throw const AuthFailure('Unexpected response.');
      }
      return data
          .cast<Map<String, dynamic>>()
          .where((r) => r['society_id'] == society)
          .toList();
    }

    void keepUnit(String id) {
      if (labels[id] case final label?) units[id] = label;
    }

    try {
      for (final row in await rows('properties/societies/$society/units')) {
        if (row case {
          'unit_id': String id,
          'unit_number': String number,
        } when number.trim().isNotEmpty) {
          labels[id] = 'Flat $number';
        }
      }
      for (final r in records) {
        keepUnit(r.unit);
      }
    } on AuthFailure catch (e) {
      if (!signedIn) rethrow;
      if (e.status == null) disconnected = true;
    }

    for (final section in Section.values) {
      if (disconnected) {
        errors[section] = 'Unable to load records. Refresh to try again.';
        continue;
      }
      final list = <HouseholdItem>[];
      try {
        if (section == Section.family || section == Section.contacts) {
          for (final resident in records) {
            final data = await rows('residents/${resident.id}/${section.path}');
            for (final r in data.where(
              (r) => r['resident_id'] == resident.id,
            )) {
              final unit = records.length > 1 ? units[resident.unit] : null;
              if (section == Section.family) {
                list.add((
                  title: r['relationship']?.toString() ?? 'Family member',
                  detail: _join([
                    unit,
                    if (r['emergency_contact'] == true) 'Emergency contact',
                    r['app_access_enabled'] == true
                        ? 'App access enabled'
                        : 'No app access',
                  ]),
                  tag: r['status']?.toString(),
                ));
              } else {
                list.add((
                  title: r['name']?.toString() ?? 'Emergency contact',
                  detail: _join([unit, r['relationship'], r['mobile']]),
                  tag: r['priority'] == null
                      ? null
                      : 'Priority ${r['priority']}',
                ));
              }
            }
          }
        } else {
          for (final r in await rows('${section.path}/societies/$society')) {
            final own = section == Section.leases
                ? r['tenant_person_id'] == person ||
                      r['owner_person_id'] == person
                : r['person_id'] == person;
            if (!own) continue;
            final id = r['unit_id'];
            if (id is String) keepUnit(id);
            final tag = r['status']?.toString();
            if (section == Section.vehicles) {
              list.add((
                title: r['registration_number'].toString(),
                detail: _join([
                  r['vehicle_type'],
                  r['make_model'],
                  r['colour'],
                  units[id],
                ]),
                tag: tag,
              ));
              continue;
            }
            final (kind, start, end) = switch (section) {
              Section.ownerships => (
                _join([
                  r['ownership_type'] ?? 'Owner',
                  if (r['share_percentage'] != null)
                    "${r['share_percentage']}%",
                ]),
                'start_date',
                'end_date',
              ),
              Section.leases => (
                r['tenant_person_id'] == person ? 'Tenant' : 'Lessor',
                'lease_start',
                'lease_end',
              ),
              _ => (
                r['occupancy_type']?.toString() ?? 'Occupancy',
                'move_in_date',
                'move_out_date',
              ),
            };
            list.add((
              title: _join([units[id], kind]),
              detail: r[end] == null
                  ? 'From ${r[start]}'
                  : '${r[start]} – ${r[end]}',
              tag: tag,
            ));
          }
        }
        items[section] = list;
      } on AuthFailure catch (e) {
        if (!signedIn) rethrow;
        errors[section] = e.status == 403 || e.status == 404
            ? 'These records are unavailable for this membership.'
            : e.message;
        if (e.status == null) disconnected = true;
      }
    }
    return SocietyHome._(
      membership,
      records,
      units: units,
      items: items,
      errors: errors,
    );
  }
}

String _join(List<Object?> values) => values
    .where((v) => v != null && v.toString().trim().isNotEmpty)
    .join(' · ');
