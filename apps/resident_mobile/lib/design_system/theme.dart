import 'package:flutter/material.dart';

// Brand and accent from UI.pdf p.1. Surface and spacing are provisional.
const navy = Color(0xff17384d);
const teal = Color(0xff167d79);
const cloud = Color(0xfff4f8fa);
const line = Color(0xffdbe5eb);
const mint = Color(0xffdef3f0);

final residentTheme = ThemeData(
  colorScheme: ColorScheme.fromSeed(seedColor: navy).copyWith(
    primary: navy,
    secondary: teal,
    onSurface: navy,
    surface: Colors.white,
  ),
  scaffoldBackgroundColor: cloud,
  appBarTheme: const AppBarTheme(
    backgroundColor: cloud,
    foregroundColor: navy,
    scrolledUnderElevation: 0,
  ),
  navigationBarTheme: const NavigationBarThemeData(
    backgroundColor: Colors.white,
    indicatorColor: mint,
    height: 72,
  ),
  inputDecorationTheme: InputDecorationTheme(
    filled: true,
    fillColor: Colors.white,
    border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
  ),
  filledButtonTheme: FilledButtonThemeData(
    style: FilledButton.styleFrom(
      minimumSize: const Size(48, 52),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
    ),
  ),
);
