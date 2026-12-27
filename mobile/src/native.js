import { Capacitor } from "@capacitor/core";
import { App as CapApp } from "@capacitor/app";
import { Haptics, ImpactStyle, NotificationType } from "@capacitor/haptics";
import { StatusBar, Style } from "@capacitor/status-bar";
import { SplashScreen } from "@capacitor/splash-screen";
import { Clipboard } from "@capacitor/clipboard";
import { Share } from "@capacitor/share";

export const isNative = Capacitor.isNativePlatform();

export async function hapticTap(heavy = false) {
  if (!isNative) return;
  try {
    await Haptics.impact({ style: heavy ? ImpactStyle.Medium : ImpactStyle.Light });
  } catch (e) {}
}

export async function hapticNotify(ok = true) {
  if (!isNative) return;
  try {
    await Haptics.notification({ type: ok ? NotificationType.Success : NotificationType.Error });
  } catch (e) {}
}

export async function syncNativeStatusBar(theme) {
  if (!isNative) return;
  const colorMap = {
    black: "#090c11",
    gray: "#181c22",
    blue: "#080f21",
    white: "#f2f4f8",
    oled: "#000000"
  };
  try {
    await StatusBar.setStyle({ style: theme === "white" ? Style.Light : Style.Dark });
    await StatusBar.setBackgroundColor({ color: colorMap[theme] || "#090c11" });
  } catch (e) {}
}

export async function hideSplashSafe() {
  if (!isNative) return;
  try {
    await SplashScreen.hide();
  } catch (e) {}
}

export async function copyToClipboard(text) {
  if (!text) return false;
  if (isNative) {
    try {
      await Clipboard.write({ string: String(text) });
      return true;
    } catch (e) {}
  }
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try {
      await navigator.clipboard.writeText(String(text));
      return true;
    } catch (e) {}
  }
  const ta = document.createElement("textarea");
  ta.value = String(text);
  ta.style.position = "fixed";
  ta.style.left = "-9999px";
  document.body.appendChild(ta);
  ta.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch (e) {}
  ta.remove();
  return ok;
}

export async function nativeShare(title, text, url) {
  if (isNative) {
    try {
      await Share.share({ title, text, url });
      return true;
    } catch (e) {
      return false;
    }
  }
  if (navigator.share) {
    try {
      await navigator.share({ title, text, url });
      return true;
    } catch (e) {
      return false;
    }
  }
  return copyToClipboard(url || text);
}

export function bindAndroidBack(handler) {
  if (!isNative) return;
  CapApp.addListener("backButton", () => {
    const handled = handler();
    if (!handled) {
      CapApp.exitApp();
    }
  });
}
