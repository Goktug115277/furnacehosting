import { initializeApp } from "firebase/app";
import {
  initializeAuth,
  browserLocalPersistence,
  onAuthStateChanged,
  signInWithEmailAndPassword,
  createUserWithEmailAndPassword,
  signOut
} from "firebase/auth";
import {
  getDatabase,
  ref,
  get,
  set,
  remove,
  onValue,
  off
} from "firebase/database";

const firebaseConfig = {
  apiKey: "AIzaSyAH1LXR1hf5J1PJFxYS-4twqoeaxw6iaSI",
  authDomain: "furnace-hosting-panel.firebaseapp.com",
  databaseURL: "https://furnace-hosting-panel-default-rtdb.europe-west1.firebasedatabase.app",
  projectId: "furnace-hosting-panel",
  storageBucket: "furnace-hosting-panel.firebasestorage.app",
  messagingSenderId: "721201654521",
  appId: "1:721201654521:web:d380fd1141797b070d9028"
};

export const fbApp = initializeApp(firebaseConfig);
export const auth = initializeAuth(fbApp, {
  persistence: browserLocalPersistence
});
export const db = getDatabase(fbApp);

export {
  onAuthStateChanged,
  signInWithEmailAndPassword,
  createUserWithEmailAndPassword,
  signOut,
  ref,
  get,
  set,
  remove,
  onValue,
  off
};

export const HEARTBEAT_TIMEOUT_MS = 20000;
export const COMMAND_TIMEOUT_MS = 20000;

let timeOffset = 0;
onValue(ref(db, ".info/serverTimeOffset"), (snap) => {
  timeOffset = Number(snap.val() || 0);
});

export function serverNow() {
  return Date.now() + timeOffset;
}

export function getHeartbeatAgeMs(meta) {
  if (!meta || !meta.lastHeartbeat) return Infinity;
  return Math.max(0, serverNow() - Number(meta.lastHeartbeat));
}

export function isHostOnline(meta) {
  if (!meta || meta.hostOffline === true || !meta.lastHeartbeat) return false;
  return getHeartbeatAgeMs(meta) <= HEARTBEAT_TIMEOUT_MS;
}

export function sendRemoteCommand(code, currentUser, meta, payload, timeoutMs = COMMAND_TIMEOUT_MS, offlineMsg = "Host offline", timeoutMsg = "Timeout") {
  return new Promise((resolve, reject) => {
    if (!currentUser) {
      reject(new Error("Not signed in"));
      return;
    }
    if (!isHostOnline(meta)) {
      reject(new Error(offlineMsg));
      return;
    }
    const cmdId = "m_" + Date.now() + "_" + Math.random().toString(36).slice(2, 8);
    const respRef = ref(db, "shares/" + code + "/responses/" + cmdId);
    const cmdRef = ref(db, "shares/" + code + "/commands/" + cmdId);
    let settled = false;

    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      off(respRef);
      reject(new Error(timeoutMsg));
    }, timeoutMs);

    onValue(respRef, (snap) => {
      if (!snap.exists() || settled) return;
      settled = true;
      clearTimeout(timer);
      off(respRef);
      resolve(snap.val());
    });

    set(cmdRef, {
      ...payload,
      uid: currentUser.uid,
      actorEmail: currentUser.email || "",
      createdAt: Date.now()
    }).catch((err) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      off(respRef);
      reject(err);
    });
  });
}
