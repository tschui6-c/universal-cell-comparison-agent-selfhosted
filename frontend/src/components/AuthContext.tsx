"use client";

import React, { createContext, useContext, useEffect, useState } from "react";
import {
  apiRequest,
  clearAuthSession,
  getStoredToken,
  getStoredUser,
  saveAuthSession,
  UserInfo,
} from "@/lib/api";

interface AuthContextValue {
  user: UserInfo | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<UserInfo>;
  register: (email: string, fullName: string, password: string, role: "researcher" | "developer") => Promise<UserInfo>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserInfo | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const token = getStoredToken();
    const cached = getStoredUser();
    if (!token) {
      setLoading(false);
      return;
    }
    if (cached) setUser(cached);
    apiRequest<UserInfo>("/api/v1/auth/me")
      .then((fresh) => {
        setUser(fresh);
        saveAuthSession(token, fresh);
      })
      .catch(() => {
        clearAuthSession();
        setUser(null);
      })
      .finally(() => setLoading(false));
  }, []);

  const login = async (email: string, password: string) => {
    const res = await apiRequest<{ access_token: string; user: UserInfo }>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    saveAuthSession(res.access_token, res.user);
    setUser(res.user);
    return res.user;
  };

  const register = async (
    email: string,
    fullName: string,
    password: string,
    role: "researcher" | "developer"
  ) => {
    const res = await apiRequest<{ access_token: string; user: UserInfo }>("/api/v1/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, full_name: fullName, password, role }),
    });
    saveAuthSession(res.access_token, res.user);
    setUser(res.user);
    return res.user;
  };

  const logout = () => {
    clearAuthSession();
    setUser(null);
  };

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
