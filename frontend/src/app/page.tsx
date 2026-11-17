import Link from "next/link";
import { ArrowRight, Check, CircleDot, Fingerprint, LockKeyhole, ShieldCheck, Sparkles, WandSparkles } from "lucide-react";
import Brand from "@/components/Brand";
import HeroBackground from "@/components/HeroBackground";
import HeroPreview from "@/components/HeroPreview";
import HowItWorks from "@/components/HowItWorks";
import FormatsSection from "@/components/FormatsSection";
import Navbar from "@/components/Navbar";
import Reveal from "@/components/Reveal";
import RotatingPhrase from "@/components/RotatingPhrase";
import FeatureIllustration from "@/components/FeatureIllustration";
import AsciiDataField from "@/components/AsciiDataField";

const features = [
  { icon: WandSparkles, title: "Data profiling", copy: "Review descriptive statistics, missing-value counts, duplicates, type issues, and IQR-based outlier flags.", tag: "Available", illustration: "profile" as const },
  { icon: CircleDot, title: "Evidence-backed insights", copy: "Read deterministic observations with supporting counts, columns, and calculation notes you can inspect.", tag: "Available", illustration: "insights" as const },
  { icon: Sparkles, title: "Interactive dashboards", copy: "Build supported charts, compare groups with statistical guardrails, and export selected results locally.", tag: "Available", illustration: "dashboard" as const },
];

export default function Home() {
  return (
    <>
      <Navbar />
      <main>
        <section className="hero-section" data-scrollspy-section="home">
          <HeroBackground />
          <div className="hero-shell">
            <div className="hero-copy">
              <div className="hero-badge nav-anchor-target" id="home"><span className="badge-dot" /> AutoAnalyst <span aria-hidden="true">·</span> A calmer way to work with data</div>
              <h1>Your data.<br /><span className="hero-title-accent">Clearer decisions.</span></h1>
              <p className="hero-description">Start with a sample dataset, explore what’s inside, and see how AutoAnalyst is designed to make data clearer and decisions more confident.</p>
              <RotatingPhrase />
              <div className="hero-actions"><Link className="button button-primary button-large" href="/workspace">Try the sample <ArrowRight size={17} /></Link><Link className="button button-secondary button-large" href="/#how-it-works">How it works <ArrowRight size={16} /></Link></div>
              <div className="hero-caption"><LockKeyhole size={14} /><span>Your data stays yours. Start with a local sample.</span></div>
            </div>
            <div className="hero-visual"><HeroPreview /></div>
          </div>
          <a className="scroll-cue" href="#how-it-works" aria-label="Scroll to explore the How it works section"><span>SCROLL TO EXPLORE</span><ArrowRight size={14} /></a>
        </section>
        <section className="trust-strip" aria-label="Product principles"><div className="trust-inner"><span><ShieldCheck size={16} /> Privacy-minded by design</span><i /><span><Check size={15} /> Start with a local demo</span><i /><span><Fingerprint size={15} /> Your work, your decisions</span></div></section>
        <section className="section feature-section" data-scrollspy-section="features">
          <div className="section-shell"><div className="section-heading feature-heading"><div className="eyebrow nav-anchor-target" id="features"><span className="eyebrow-icon"><Sparkles size={14} /></span> LESS FRICTION, MORE CLARITY</div><Reveal className="feature-heading-copy"><h2>Good analysis should<br /><span className="text-muted">feel within reach.</span></h2><p>AutoAnalyst is taking shape around a simple idea: useful data work should be easier to start and easier to understand.</p></Reveal></div>
            <div className="feature-grid">{features.map(({ icon: Icon, title, copy, tag, illustration }, index) => <Reveal key={title} delay={index * 0.08}><article className="feature-card"><div className="feature-card-top"><span className="feature-icon"><Icon size={20} strokeWidth={1.8} /></span><span className="feature-tag">{tag}</span></div><FeatureIllustration type={illustration} /><h3>{title}</h3><p>{copy}</p></article></Reveal>)}</div>
          </div>
        </section>
        <FormatsSection />
        <HowItWorks />
        <section className="section about-section" data-scrollspy-section="about" aria-labelledby="about-title">
          <div className="section-shell about-layout">
            <div className="about-intro"><div className="eyebrow nav-anchor-target" id="about"><span className="eyebrow-icon"><Fingerprint size={14} /></span> ABOUT AUTOANALYST</div><Reveal className="about-title-reveal"><h2 id="about-title">A clearer way to<br /><span className="text-muted">ask better questions.</span></h2></Reveal></div>
            <Reveal className="about-copy"><p className="about-lede">AutoAnalyst is a browser-based data exploration workspace designed to make analysis easier to start and easier to verify.</p><p>It was created to reduce the friction between a dataset and the questions someone wants to ask. The goal is to help people explore data with more clarity while keeping the steps and evidence understandable.</p><p>Current tools include local dataset parsing, descriptive profiling, rule-based findings, interactive charts, two-group statistical comparisons, reversible cleaning, and local report downloads. Results are deterministic; the product does not use an AI model to generate these analyses. Statistical outputs depend on the selected types, data quality, and study assumptions.</p><div className="about-status"><span className="about-status-mark"><span /></span><div><strong>Current status</strong><p>Browser-local uploads, profiling, visualizations, group comparisons, reversible cleaning, and exports are available. The workflow continues to be tested and refined.</p></div></div></Reveal>
          </div>
        </section>
        <section className="privacy-section" data-scrollspy-section="privacy"><div className="privacy-glow" aria-hidden="true" /><div className="section-shell privacy-layout"><Reveal className="privacy-copy"><div className="eyebrow eyebrow-light"><span className="eyebrow-icon"><LockKeyhole size={14} /></span> PRIVATE BY DEFAULT</div><h2>Your data is personal.<br />Your analysis should be, too.</h2><p>Your dataset is processed in this browser tab. Preview a local file or start with the bundled synthetic sample; dataset values are not sent to AutoAnalyst’s server.</p><Link className="privacy-link" href="/workspace">Try the sample <ArrowRight size={15} /></Link></Reveal><Reveal className="privacy-card"><div className="privacy-card-icon"><ShieldCheck size={21} /></div><div><strong>Browser-only preview</strong><p>Files parsed in this tab<br />No dataset upload request</p></div><span className="privacy-live"><i /> READY</span><div className="privacy-divider" /><div className="privacy-check"><Check size={15} /> Synthetic demonstration records</div><div className="privacy-check"><Check size={15} /> Inspect columns and missing values</div><div className="privacy-check muted-check"><CircleDot size={15} /> Local file and pasted data preview</div></Reveal></div></section>
        <AsciiDataField />
        <section className="final-cta" data-scrollspy-section="final-cta"><Reveal className="final-cta-inner"><div className="cta-orbit orbit-one" /><div className="cta-orbit orbit-two" /><span className="cta-kicker">A good place to begin</span><h2>Bring a little clarity<br />to your next decision.</h2><p>Explore the bundled sample dataset in your workspace.</p><Link className="button button-light button-large" href="/workspace">Try the sample <ArrowRight size={17} /></Link></Reveal></section>
      </main>
      <footer className="site-footer" data-scrollspy-section="footer"><div className="footer-main"><Brand /><p>Make better sense of your data.</p><Link href="/workspace">Try the sample <ArrowRight size={14} /></Link></div><div className="footer-bottom"><span>© 2026 AutoAnalyst</span><span>Thoughtful analysis, one step at a time.</span><Link href="/">Back to top →</Link></div></footer>
    </>
  );
}
