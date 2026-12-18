// ignore: avoid_web_libraries_in_flutter
import 'dart:html' as html;

/// 스크립트로 연 창만 실제로 닫힌다. 안 닫히면 호출 쪽 안내 화면으로 대체.
bool tryCloseWindow() {
  html.window.close();
  return true;
}
