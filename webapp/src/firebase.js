import { initializeApp } from "firebase/app";
import { getAnalytics, isSupported } from "firebase/analytics";
import { getAuth, GoogleAuthProvider } from "firebase/auth";

const firebaseConfig = {
  apiKey: "AIzaSyD1gpVIfusJpev7XzVG5xzWUSrfGFbzXeg",
  authDomain: "ytratingsystem.firebaseapp.com",
  projectId: "ytratingsystem",
  storageBucket: "ytratingsystem.firebasestorage.app",
  messagingSenderId: "130961481588",
  appId: "1:130961481588:web:cb22fa801fce67587bd621",
  measurementId: "G-TVD9K4DPKG",
};

const firebaseApp = initializeApp(firebaseConfig);
export const auth = getAuth(firebaseApp);
export const googleProvider = new GoogleAuthProvider();
googleProvider.setCustomParameters({ prompt: "select_account" });

isSupported()
  .then((supported) => {
    if (supported) getAnalytics(firebaseApp);
  })
  .catch(() => {});
