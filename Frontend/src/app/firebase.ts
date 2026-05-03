import { initializeApp } from 'firebase/app';
import { getAuth } from 'firebase/auth';

const firebaseConfig = {
  apiKey: 'AIzaSyBeekmYLgs9L9QGfn_W6zyV_HbXMqXTkB4',
  authDomain: 'labschedulling.firebaseapp.com',
  projectId: 'labschedulling',
  storageBucket: 'labschedulling.firebasestorage.app',
  messagingSenderId: '776747277546',
  appId: '1:776747277546:web:9feb1ebe3fea3f1b794b93',
  measurementId: 'G-G99Y79Y80D',
};

const app = initializeApp(firebaseConfig);
export const auth = getAuth(app);
