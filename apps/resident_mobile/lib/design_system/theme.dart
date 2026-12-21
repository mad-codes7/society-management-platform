import 'package:flutter/material.dart';

// Provisional palette until the team supplies the Figma library.
final residentTheme = ThemeData(
  colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xff00695c)),
  scaffoldBackgroundColor: const Color(0xfff4f7f6),
  inputDecorationTheme: const InputDecorationTheme(
    border: OutlineInputBorder(),
  ),
  filledButtonTheme: FilledButtonThemeData(
    style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(52)),
  ),
);
