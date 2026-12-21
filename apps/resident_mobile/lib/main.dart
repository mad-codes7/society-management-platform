import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'core/auth_api.dart';
import 'design_system/theme.dart';
import 'features/auth/sign_in.dart';

void main() {
  const url = String.fromEnvironment('API_ORIGIN');
  AuthApi? api;
  if (url.isNotEmpty) {
    try {
      api = AuthApi(Uri.parse(url), http.Client());
    } on FormatException {
      /* Invalid configuration stays in preview. */
    } on ArgumentError {
      /* Never send credentials over plain HTTP. */
    }
  }
  runApp(ResidentApp(api: api));
}

class ResidentApp extends StatelessWidget {
  final AuthApi? api;
  const ResidentApp({super.key, this.api});
  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Society Resident',
    theme: residentTheme,
    debugShowCheckedModeBanner: false,
    routes: {
      '/': (_) => SignIn(api: api),
      '/preview': (_) => Scaffold(
        appBar: AppBar(title: const Text("Resident preview")),
        body: const Center(child: Text('Preview only • No connected society')),
      ),
    },
  );
}
