"use client";

import Link from "next/link";
import { Menu, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import Brand from "@/components/Brand";
import ThemeToggle from "@/components/ThemeToggle";

const links = [
  { label: "Home", id: "home", href: "/" },
  { label: "Features", id: "features", href: "/#features" },
  { label: "Formats", id: "formats", href: "/#formats" },
  { label: "How It Works", id: "how-it-works", href: "/#how-it-works" },
  { label: "About", id: "about", href: "/#about" },
];

export default function Navbar() {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState("home");
  const activeRef = useRef("home");
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const navRef = useRef<HTMLElement>(null);
  const scrollLocked = useRef(false);
  const scrollLockTimer = useRef<number | null>(null);

  useEffect(() => {
    const nav = navRef.current;
    if (!nav) return;
    const root = document.documentElement;
    const regions = [...document.querySelectorAll<HTMLElement>("[data-scrollspy-section]")];
    const intersecting = new Set<Element>();
    let observer: IntersectionObserver | undefined;

    const updateActiveFromVisible = () => {
      if (scrollLocked.current || !intersecting.size) return;
      const navOffset = Number.parseFloat(getComputedStyle(root).getPropertyValue("--nav-offset")) || nav.getBoundingClientRect().bottom;
      const selected = [...intersecting].sort((a, b) => Math.abs(a.getBoundingClientRect().top - navOffset - 24) - Math.abs(b.getBoundingClientRect().top - navOffset - 24))[0];
      const id = selected?.getAttribute("data-scrollspy-section");
      if (!id || id === activeRef.current) return;
      activeRef.current = id;
      const isNavigationTarget = links.some((link) => link.id === id);
      setActive(isNavigationTarget ? id : "");
      const nextHash = isNavigationTarget ? `#${id}` : "";
      if (window.location.hash !== nextHash) window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${nextHash}`);
    };

    const observeSections = (offset: number) => {
      observer?.disconnect();
      intersecting.clear();
      const nextObserver = new IntersectionObserver((entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) intersecting.add(entry.target);
          else intersecting.delete(entry.target);
        }
        updateActiveFromVisible();
      }, { rootMargin: `-${Math.round(offset + 24)}px 0px -58% 0px`, threshold: 0 });
      observer = nextObserver;
      regions.forEach((region) => nextObserver.observe(region));
    };

    const measureNav = () => {
      const offset = nav.getBoundingClientRect().bottom;
      root.style.setProperty("--nav-offset", `${Math.ceil(offset)}px`);
      observeSections(offset);
    };
    const resizeObserver = new ResizeObserver(measureNav);
    resizeObserver.observe(nav);
    window.addEventListener("resize", measureNav);

    const onPopState = () => {
      const id = window.location.hash.slice(1) || "home";
      if (links.some((link) => link.id === id)) {
        activeRef.current = id;
        setActive(id);
      }
      scrollLocked.current = true;
      if (scrollLockTimer.current !== null) window.clearTimeout(scrollLockTimer.current);
      scrollLockTimer.current = window.setTimeout(() => {
        scrollLocked.current = false;
        updateActiveFromVisible();
      }, 700);
    };
    const onScrollEnd = () => {
      scrollLocked.current = false;
      if (scrollLockTimer.current !== null) window.clearTimeout(scrollLockTimer.current);
      updateActiveFromVisible();
    };
    window.addEventListener("popstate", onPopState);
    window.addEventListener("scrollend", onScrollEnd);
    measureNav();

    return () => {
      observer?.disconnect();
      resizeObserver.disconnect();
      window.removeEventListener("resize", measureNav);
      window.removeEventListener("popstate", onPopState);
      window.removeEventListener("scrollend", onScrollEnd);
      if (scrollLockTimer.current !== null) window.clearTimeout(scrollLockTimer.current);
    };
  }, []);

  const beginNavigation = (id: string) => {
    activeRef.current = id;
    setActive(id);
    scrollLocked.current = true;
    if (scrollLockTimer.current !== null) window.clearTimeout(scrollLockTimer.current);
    scrollLockTimer.current = window.setTimeout(() => {
      scrollLocked.current = false;
    }, 1250);
    if (id === "home") window.scrollTo({ top: 0, behavior: "smooth" });
    setOpen(false);
  };

  return (
    <header className="site-header" onKeyDown={(event) => {
      if (event.key === "Escape" && open) {
        setOpen(false);
        menuButtonRef.current?.focus();
      }
    }}>
      <nav ref={navRef} className="nav-shell" aria-label="Main navigation">
        <Brand />
        <div className="nav-links">{links.map(({ label, id, href }) => <Link key={id} href={href} scroll={id !== "home"} aria-current={active === id ? "location" : undefined} className={active === id ? "active" : undefined} onClick={() => beginNavigation(id)}>{label}</Link>)}</div>
        <div className="nav-actions"><ThemeToggle /><Link className="button button-small button-primary nav-cta" href="/workspace?source=upload">Upload your data <span aria-hidden="true">→</span></Link></div>
        <button ref={menuButtonRef} type="button" className="mobile-menu-toggle" aria-label={open ? "Close navigation menu" : "Open navigation menu"} aria-controls="mobile-navigation" aria-expanded={open} onClick={() => setOpen((value) => !value)}>{open ? <X size={21} /> : <Menu size={21} />}</button>
      </nav>
      <div className="mobile-nav" id="mobile-navigation" hidden={!open}>{links.map(({ label, id, href }) => <Link key={id} href={href} scroll={id !== "home"} aria-current={active === id ? "location" : undefined} className={active === id ? "active" : undefined} onClick={() => beginNavigation(id)}>{label}</Link>)}<div className="mobile-nav-actions"><ThemeToggle /><Link className="button button-primary nav-cta" href="/workspace?source=upload" onClick={() => setOpen(false)}>Upload your data <span aria-hidden="true">→</span></Link></div></div>
    </header>
  );
}
