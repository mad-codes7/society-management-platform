import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'core/auth_api.dart';
import 'design_system/theme.dart';
import 'features/auth/guard_sign_in.dart';
import 'offline_queue/offline_queue_db.dart';

void main() {
  const url = String.fromEnvironment('API_ORIGIN');
  GuardAuthApi? api;
  if (url.isNotEmpty) {
    try {
      api = GuardAuthApi(Uri.parse(url), http.Client());
    } on FormatException {
      /* Invalid configuration stays in explicitly marked preview mode. */
    } on ArgumentError {
      /* Plain HTTP outside local development is blocked. */
    }
  }
  runApp(SecurityApp(api: api));
}

class SecurityApp extends StatelessWidget {
  const SecurityApp({
    super.key,
    this.api,
    this.operationalQueueDb,
    this.previewQueueDb,
  });

  final GuardAuthApi? api;
  final Future<OfflineQueueDb> Function()? operationalQueueDb;
  final Future<OfflineQueueDb> Function()? previewQueueDb;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Society Security Guard',
      theme: securityTheme,
      debugShowCheckedModeBanner: false,
      home: GuardSignInScreen(
        api: api,
        operationalQueueDb: operationalQueueDb,
        previewQueueDb: previewQueueDb,
      ),
    );
  }
}
