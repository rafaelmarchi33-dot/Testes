"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { getAuth } from "@/lib/api";

export default function Home() {
  const r = useRouter();
  useEffect(() => { r.replace(getAuth() ? "/dashboard" : "/login"); }, [r]);
  return null;
}
