import 'package:flutter/material.dart';

// Brand and accent tokens aligned with Figma 00 / Foundations.
const navy = Color(0xff17384d);
const teal = Color(0xff167d79);
const cloud = Color(0xfff4f8fa);
const line = Color(0xffdbe5eb);
const mint = Color(0xffdef3f0);
const amberSurface = Color(0xfffff4e5);
const amberInk = Color(0xff9a5400);
const coralSurface = Color(0xfffdecea);
const coralInk = Color(0xffb42318);

final securityTheme = ThemeData(
  colorScheme: ColorScheme.fromSeed(seedColor: navy).copyWith(
    primary: navy,
    secondary: teal,
    onSurface: navy,
    surface: Colors.white,
    error: coralInk,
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
    border: OutlineInputBorder(
      borderRadius: BorderRadius.circular(12),
      borderSide: const BorderSide(color: line),
    ),
    enabledBorder: OutlineInputBorder(
      borderRadius: BorderRadius.circular(12),
      borderSide: const BorderSide(color: line),
    ),
  ),
  filledButtonTheme: FilledButtonThemeData(
    style: FilledButton.styleFrom(
      minimumSize: const Size(48, 52),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
    ),
  ),
  outlinedButtonTheme: OutlinedButtonThemeData(
    style: OutlinedButton.styleFrom(
      minimumSize: const Size(48, 46),
      side: const BorderSide(color: line),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
    ),
  ),
);
