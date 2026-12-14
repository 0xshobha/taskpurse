"use client";
import { usePathname } from "next/navigation";
import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
export function HeaderAction() {
  const work = usePathname() === "/research";
  return (
    <Link className="button dark" href={work ? "/#budget" : "/research"}>
      {work ? "Budget preview" : "Open app"} <ArrowUpRight size={17} />
    </Link>
  );
}
