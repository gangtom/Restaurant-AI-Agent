import React from "react";
import {
  ArrowUpRight,
  Award,
  Clock,
  MapPin,
  Quote,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Star,
  Utensils,
} from "lucide-react";
import type { OutletInfo } from "../types";

interface LuxuryBrandSiteProps {
  outlets: OutletInfo[];
  selectedOutletId: string;
  onOpenConcierge: (outletId?: string, prefillPrompt?: string) => void;
  onOpenGlassBox: () => void;
}

interface HouseEditorialMeta {
  id: string;
  shortCity: string;
  neighborhood: string;
  image: string;
  imageAlt: string;
  tagline: string;
  signatureHighlight: string;
  kitchenNote: string;
  samplePrompt: string;
}

const HOUSE_EDITORIAL: HouseEditorialMeta[] = [
  {
    id: "nyc_soho",
    shortCity: "New York",
    neighborhood: "SoHo · 142 Mercer Street",
    image: "/images/nyc-soho.jpg",
    imageAlt: "Mercer & Vine New York SoHo private dining room with walnut table and wine cellar",
    tagline: "Contemporary American dining framed by cast-iron arches and an 18-seat Private Dining Room.",
    signatureHighlight: "Dry-Aged Hudson Valley Duck · 18-Seat Wine Cellar PDR",
    kitchenNote: "Smart-elegant evening attire · Dedicated valet on Mercer St",
    samplePrompt: "What are your dinner hours and dress code in New York SoHo?",
  },
  {
    id: "sf_jackson_sq",
    shortCity: "San Francisco",
    neighborhood: "Jackson Square · 468 Jackson Street",
    image: "/images/sf-jackson.jpg",
    imageAlt: "Olive-oil poached Pacific halibut plated on stoneware at Mercer & Vine San Francisco",
    tagline: "Coastal Californian tasting & à la carte rooted in Pacific harvests and serene culinary craft.",
    signatureHighlight: "Olive-Oil Poached Pacific Halibut · Dedicated Nut-Free Station",
    kitchenNote: "Dedicated nut-free prep line · Thoughtful vegetarian & vegan tasting",
    samplePrompt: "What vegetarian and nut-free options do you offer in San Francisco?",
  },
  {
    id: "chi_west_loop",
    shortCity: "Chicago",
    neighborhood: "West Loop · 912 W Fulton Market",
    image: "/images/chi-westloop.jpg",
    imageAlt: "Mercer & Vine Chicago West Loop wood-fired oak hearth and leather dining booths",
    tagline: "Live-fire oak hearth steakhouse and chilled raw bar in a restored timber-and-brick loft.",
    signatureHighlight: "Wood-Fired Prime Cuts · Chilled Raw Bar",
    kitchenNote: "Transparent kitchen preparation & attentive dietary care",
    samplePrompt: "What are your signature wood-fired mains in Chicago?",
  },
  {
    id: "mia_brickell",
    shortCity: "Miami",
    neighborhood: "Brickell · 1100 Brickell Bay Drive",
    image: "/images/mia-brickell.jpg",
    imageAlt: "Mercer & Vine Miami Brickell candlelit travertine dining terrace overlooking the bay",
    tagline: "Latin-inspired coastal fine dining on a candlelit travertine terrace — effortlessly bilingual.",
    signatureHighlight: "Biscayne Bay Terrace · English & Español Hospitality",
    kitchenNote: "Resort-elegant terrace · Bilingual dining room & concierge",
    samplePrompt: "¿Qué platos recomiendan en la terraza de Miami esta noche?",
  },
];

const ACCOLADES = [
  {
    organization: "MICHELIN Guide",
    honor: "Selected Dining Rooms",
    detail: "New York SoHo & San Francisco Jackson Square · 2024–2026",
  },
  {
    organization: "James Beard Foundation",
    honor: "Outstanding Hospitality Semifinalist",
    detail: "Recognized for gracious, unhurried service across four cities",
  },
  {
    organization: "Wine Spectator",
    honor: "Best of Award of Excellence",
    detail: "1,400+ cellar selections & bespoke zero-proof pairings",
  },
  {
    organization: "AAA Four Diamond",
    honor: "Distinguished Fine Dining",
    detail: "Awarded to all four Mercer & Vine flagship houses",
  },
];

const GUEST_REVIEWS = [
  {
    quote:
      "We hosted our parents' anniversary in the SoHo Cellar Room for sixteen guests. The dry-aged duck breast was unforgettable, and the sommelier paired a zero-proof hibiscus infusion that felt just as considered as the Burgundy.",
    author: "Claire & Daniel H.",
    location: "New York · SoHo",
    occasion: "Private Dining Anniversary",
  },
  {
    quote:
      "Dining out with a severe tree-nut allergy usually means ten minutes of anxious back-and-forth. In San Francisco, the team immediately guided us to their dedicated nut-free line — the poached Pacific halibut was serene and effortless.",
    author: "Priya R.",
    location: "San Francisco · Jackson Square",
    occasion: "Evening Tasting",
  },
  {
    quote:
      "You smell the white oak hearth the moment you step into West Loop. Crisp service, warm leather booths, and a kitchen that actually knows every single sauce and garnish without guessing.",
    author: "Marcus T.",
    location: "Chicago · West Loop",
    occasion: "Client Dinner",
  },
  {
    quote:
      "La terraza en Brickell al atardecer es mágica. Our family switched between English and Spanish all evening and felt completely at home from the first welcome to the citrus sorbet.",
    author: "Sofía M.",
    location: "Miami · Brickell",
    occasion: "Family Celebration",
  },
];

export const LuxuryBrandSite: React.FC<LuxuryBrandSiteProps> = ({
  outlets,
  selectedOutletId,
  onOpenConcierge,
  onOpenGlassBox,
}) => {
  const outletMap = new Map(outlets.map((o) => [o.id, o]));

  return (
    <div className="min-h-screen bg-[#FAF8F5] text-[#1C1917]">
      {/* Sticky Editorial Navigation */}
      <header className="sticky top-0 z-30 border-b border-[#E7E2DA]/90 bg-[#FAF8F5]/98 backdrop-blur-md">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-4 lg:px-10">
          <a href="#top" className="group flex flex-col">
            <span className="font-serif text-xl font-medium tracking-[0.14em] text-[#1C1917] sm:text-2xl">
              MERCER &amp; VINE
            </span>
            <span className="text-[10px] font-medium uppercase tracking-[0.28em] text-[#B08D57]">
              Hospitality Group
            </span>
          </a>

          <nav
            aria-label="Primary"
            className="hidden items-center gap-7 text-xs font-medium uppercase tracking-[0.18em] text-[#57534E] md:flex"
          >
            <a href="#houses" className="transition hover:text-[#1C1917]">
              Our Houses
            </a>
            <a href="#craft" className="transition hover:text-[#1C1917]">
              Culinary Craft
            </a>
            <a href="#private-dining" className="transition hover:text-[#1C1917]">
              Private Dining
            </a>
            <a href="#accolades" className="transition hover:text-[#1C1917]">
              Recognition
            </a>
            <a href="#reviews" className="transition hover:text-[#1C1917]">
              Reflections
            </a>
          </nav>

          <div className="flex items-center gap-3">
            <button
              id="nav-glassbox-btn"
              type="button"
              onClick={onOpenGlassBox}
              title="Open Glass-Box Architecture Inspector"
              className="hidden items-center gap-1.5 rounded-full border border-[#E7E2DA] bg-white/80 px-3 py-1.5 text-[11px] font-medium text-[#57534E] transition hover:border-[#B08D57] hover:text-[#1C1917] sm:inline-flex"
            >
              <SlidersHorizontal className="h-3.5 w-3.5 text-[#B08D57]" />
              <span>Glass-Box</span>
            </button>
            <button
              id="nav-reserve-btn"
              type="button"
              onClick={() => onOpenConcierge(selectedOutletId)}
              className="rounded-full bg-[#1C1917] px-5 py-2 text-xs font-medium uppercase tracking-[0.16em] text-[#FAF8F5] shadow-sm transition hover:bg-[#292524]"
            >
              Reserve
            </button>
          </div>
        </div>
      </header>

      <main id="top">
        {/* Full-Bleed Editorial Hero */}
        <section className="relative flex min-h-[84vh] items-end overflow-hidden bg-[#1C1917]">
          <img
            src="/images/hero-dining.jpg"
            alt="Candlelit alabaster dining room at Mercer & Vine Hospitality"
            className="absolute inset-0 h-full w-full object-cover object-center opacity-80 transition duration-1000"
          />
          <div className="absolute inset-0 bg-gradient-to-t from-[#141210]/90 via-[#141210]/40 to-[#141210]/20" />

          <div className="relative z-10 mx-auto w-full max-w-7xl px-6 pb-16 pt-28 lg:px-10 lg:pb-24">
            <div className="max-w-2xl">
              <p className="mb-4 text-xs font-medium uppercase tracking-[0.3em] text-[#D4B483]">
                New York · San Francisco · Chicago · Miami
              </p>
              <h1 className="font-serif text-4xl font-normal leading-[1.08] tracking-tight text-[#FAF8F5] sm:text-5xl lg:text-6xl">
                Four Cities. One Unhurried Evening.
              </h1>
              <p className="mt-5 max-w-xl text-sm leading-relaxed text-[#E7E2DA]/90 sm:text-base">
                Seasonal American craft, live-fire oak hearths, and coastal tasting rooms — paired
                with attentive personal concierge service in English and Spanish, up to two months
                in advance.
              </p>

              <div className="mt-9 flex flex-wrap items-center gap-4">
                <button
                  id="hero-concierge-btn"
                  type="button"
                  onClick={() => onOpenConcierge(selectedOutletId)}
                  className="inline-flex items-center gap-2.5 rounded-full bg-[#B08D57] px-6 py-3.5 text-xs font-medium uppercase tracking-[0.18em] text-[#FAF8F5] shadow-lg transition hover:bg-[#9C7A46]"
                >
                  <span>Speak with our Concierge</span>
                  <ArrowUpRight className="h-4 w-4" />
                </button>
                <a
                  href="#houses"
                  className="inline-flex items-center gap-2 rounded-full border border-[#FAF8F5]/35 bg-[#FAF8F5]/10 px-6 py-3.5 text-xs font-medium uppercase tracking-[0.18em] text-[#FAF8F5] backdrop-blur-sm transition hover:border-[#FAF8F5]/70 hover:bg-[#FAF8F5]/15"
                >
                  Explore Our Four Houses
                </a>
              </div>
            </div>
          </div>
        </section>

        {/* Quiet Editorial Philosophy Strip */}
        <section className="border-b border-[#E7E2DA] bg-[#F3EFE8]/65">
          <div className="mx-auto grid max-w-7xl grid-cols-1 divide-y divide-[#E7E2DA] px-6 py-8 md:grid-cols-3 md:divide-x md:divide-y-0 lg:px-10">
            <div className="py-4 md:px-6 md:py-0 md:first:pl-0">
              <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-[#B08D57]">
                Advance Reservations
              </p>
              <p className="mt-1.5 font-serif text-lg text-[#1C1917]">
                Tables Open Two Months Ahead
              </p>
              <p className="mt-1 text-xs leading-relaxed text-[#57534E]">
                Unhurried evening seatings across all four dining rooms with effortless confirmation and personal care.
              </p>
            </div>
            <div className="py-4 md:px-6 md:py-0">
              <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-[#B08D57]">
                Dietary Confidence
              </p>
              <p className="mt-1.5 font-serif text-lg text-[#1C1917]">
                Chef-Guided Ingredient Care
              </p>
              <p className="mt-1 text-xs leading-relaxed text-[#57534E]">
                Every sauce, garnish, and prep station is transparently documented so guests with allergies dine at ease.
              </p>
            </div>
            <div className="py-4 md:px-6 md:py-0 md:last:pr-0">
              <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-[#B08D57]">
                Warm Welcome
              </p>
              <p className="mt-1.5 font-serif text-lg text-[#1C1917]">
                English &amp; Español Hospitality
              </p>
              <p className="mt-1 text-xs leading-relaxed text-[#57534E]">
                Converse naturally in English or Spanish with our concierge desk — no phone trees or delays.
              </p>
            </div>
          </div>
        </section>

        {/* Our Four Flagship Houses */}
        <section id="houses" className="mx-auto max-w-7xl px-6 py-20 lg:px-10 lg:py-28">
          <div className="flex flex-col justify-between gap-6 border-b border-[#E7E2DA] pb-8 md:flex-row md:items-end">
            <div>
              <p className="text-xs font-medium uppercase tracking-[0.26em] text-[#B08D57]">
                Our Four Houses
              </p>
              <h2 className="mt-3 font-serif text-3xl font-normal tracking-tight text-[#1C1917] sm:text-4xl">
                Distinct Neighborhoods, Shared Devotion
              </h2>
            </div>
            <p className="max-w-md text-sm leading-relaxed text-[#57534E]">
              Select any dining room to speak with our Maître D&apos; Concierge regarding evening
              availability, seasonal dishes, or dietary accommodations.
            </p>
          </div>

          <div className="mt-12 grid grid-cols-1 gap-10 md:grid-cols-2 lg:gap-12">
            {HOUSE_EDITORIAL.map((house) => {
              const live = outletMap.get(house.id);
              const hoursLabel = live
                ? `${live.open_time} – ${live.close_time} (last seating ${live.last_seating_time})`
                : "5:00 PM – 11:00 PM";
              const isSelected = selectedOutletId === house.id;

              return (
                <article
                  key={house.id}
                  className="group flex flex-col overflow-hidden rounded-2xl border border-[#E7E2DA] bg-white shadow-[0_8px_30px_rgb(28,25,23,0.04)] transition duration-300 hover:-translate-y-0.5 hover:border-[#B08D57]/60 hover:shadow-[0_14px_40px_rgb(28,25,23,0.08)]"
                >
                  <div className="relative aspect-[4/3] overflow-hidden bg-[#1C1917]">
                    <img
                      src={house.image}
                      alt={house.imageAlt}
                      loading="lazy"
                      className="h-full w-full object-cover transition duration-700 group-hover:scale-[1.03]"
                    />
                    <div className="absolute inset-x-0 bottom-0 h-24 bg-gradient-to-t from-[#141210]/70 to-transparent" />
                    <div className="absolute bottom-4 left-5 right-5 flex items-end justify-between">
                      <div>
                        <p className="text-[11px] font-medium uppercase tracking-[0.22em] text-[#E7D5B8]">
                          {live?.cuisine || house.shortCity}
                        </p>
                        <h3 className="font-serif text-2xl font-normal text-[#FAF8F5]">
                          {house.shortCity}
                        </h3>
                      </div>
                      {isSelected && (
                        <span className="rounded-full bg-[#FAF8F5]/90 px-2.5 py-1 text-[10px] font-medium uppercase tracking-[0.16em] text-[#1C1917]">
                          Active
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="flex flex-1 flex-col justify-between p-6 sm:p-7">
                    <div>
                      <p className="flex items-center gap-1.5 text-xs font-medium text-[#78716C]">
                        <MapPin className="h-3.5 w-3.5 text-[#B08D57]" />
                        <span>{live?.address || house.neighborhood}</span>
                      </p>
                      <p className="mt-3 text-sm leading-relaxed text-[#44403C]">
                        {house.tagline}
                      </p>

                      <div className="mt-5 space-y-2 border-t border-[#F0ECE4] pt-4 text-xs text-[#57534E]">
                        <p className="flex items-center gap-2">
                          <Utensils className="h-3.5 w-3.5 shrink-0 text-[#B08D57]" />
                          <span>{house.signatureHighlight}</span>
                        </p>
                        <p className="flex items-center gap-2">
                          <Clock className="h-3.5 w-3.5 shrink-0 text-[#B08D57]" />
                          <span>{hoursLabel}</span>
                        </p>
                        <p className="flex items-center gap-2">
                          <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-[#B08D57]" />
                          <span>{house.kitchenNote}</span>
                        </p>
                      </div>
                    </div>

                    <div className="mt-6 flex flex-wrap items-center gap-3 pt-2">
                      <button
                        id={`house-concierge-${house.id}`}
                        type="button"
                        onClick={() => onOpenConcierge(house.id)}
                        className="inline-flex items-center gap-1.5 rounded-full bg-[#1C1917] px-4 py-2 text-xs font-medium tracking-wide text-[#FAF8F5] transition hover:bg-[#292524]"
                      >
                        <span>Reserve {house.shortCity}</span>
                        <ArrowUpRight className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => onOpenConcierge(house.id, house.samplePrompt)}
                        className="rounded-full border border-[#E7E2DA] px-4 py-2 text-xs font-medium text-[#57534E] transition hover:border-[#B08D57] hover:text-[#1C1917]"
                      >
                        Explore Menu
                      </button>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        </section>

        {/* Culinary Craft & Thoughtful Dietary Care */}
        <section id="craft" className="border-y border-[#E7E2DA] bg-[#F3EFE8]/70 py-20 lg:py-28">
          <div className="mx-auto grid max-w-7xl grid-cols-1 items-center gap-12 px-6 lg:grid-cols-12 lg:px-10">
            <div className="lg:col-span-6">
              <p className="text-xs font-medium uppercase tracking-[0.26em] text-[#B08D57]">
                Culinary Craft &amp; Care
              </p>
              <h2 className="mt-3 font-serif text-3xl font-normal leading-tight text-[#1C1917] sm:text-4xl">
                Every Ingredient Accounted For. Every Guest Welcome at the Table.
              </h2>
              <p className="mt-5 text-sm leading-relaxed text-[#44403C] sm:text-base">
                Great hospitality means never having to wonder what is in your dish. Our chefs
                document every compound butter, reduction, spice level, and preparation station
                across all four houses — from San Francisco&apos;s dedicated nut-free prep line to
                vegetarian, halal-friendly, alcohol-free, and family-friendly selections.
              </p>
              <p className="mt-4 text-sm leading-relaxed text-[#57534E]">
                Whenever a seasonal catch or daily artisanal bread involves rotating ingredients or
                shared kitchen equipment, our dining room host and chef step in personally before
                anything reaches your table.
              </p>

              <div className="mt-8 flex flex-wrap gap-3">
                <button
                  id="craft-allergen-btn"
                  type="button"
                  onClick={() =>
                    onOpenConcierge(
                      "sf_jackson_sq",
                      "What vegetarian and kid-friendly dishes do you have in San Francisco?"
                    )
                  }
                  className="inline-flex items-center gap-2 rounded-full bg-[#1C1917] px-5 py-3 text-xs font-medium uppercase tracking-[0.16em] text-[#FAF8F5] transition hover:bg-[#292524]"
                >
                  <Sparkles className="h-3.5 w-3.5 text-[#D4B483]" />
                  <span>Ask About Tonight&apos;s Menu</span>
                </button>
              </div>
            </div>

            <div className="lg:col-span-6">
              <div className="overflow-hidden rounded-2xl border border-[#E7E2DA] bg-white p-3 shadow-sm">
                <img
                  src="/images/sf-jackson.jpg"
                  alt="Olive-oil poached Pacific halibut prepared at our dedicated nut-free station"
                  loading="lazy"
                  className="aspect-[4/3] w-full rounded-xl object-cover"
                />
                <div className="flex items-center justify-between px-2 pb-1 pt-3 text-xs text-[#57534E]">
                  <span className="font-serif text-sm italic text-[#1C1917]">
                    Olive-Oil Poached Pacific Halibut · Jackson Square
                  </span>
                  <span className="text-[11px] uppercase tracking-[0.16em] text-[#B08D57]">
                    Nut-Free Station
                  </span>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Awards & Recognition */}
        <section id="accolades" className="mx-auto max-w-7xl px-6 py-20 lg:px-10 lg:py-24">
          <div className="text-center">
            <p className="text-xs font-medium uppercase tracking-[0.28em] text-[#B08D57]">
              Awards &amp; Recognition
            </p>
            <h2 className="mt-3 font-serif text-3xl font-normal tracking-tight text-[#1C1917] sm:text-4xl">
              Honored Across Four Dining Rooms
            </h2>
          </div>

          <div className="mt-12 grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
            {ACCOLADES.map((item) => (
              <div
                key={item.organization}
                className="flex flex-col items-center rounded-2xl border border-[#E7E2DA] bg-white px-6 py-8 text-center shadow-[0_4px_20px_rgba(28,25,23,0.03)]"
              >
                <span className="flex h-10 w-10 items-center justify-center rounded-full bg-[#F3EFE8] text-[#B08D57]">
                  <Award className="h-5 w-5" />
                </span>
                <p className="mt-4 text-[11px] font-semibold uppercase tracking-[0.22em] text-[#B08D57]">
                  {item.organization}
                </p>
                <h3 className="mt-2 font-serif text-xl font-medium text-[#1C1917]">
                  {item.honor}
                </h3>
                <p className="mt-2 text-xs leading-relaxed text-[#57534E]">{item.detail}</p>
              </div>
            ))}
          </div>
        </section>

        {/* Private Dining & Hospitality Details */}
        <section
          id="private-dining"
          className="border-y border-[#E7E2DA] bg-[#F3EFE8]/55 py-20 lg:py-28"
        >
          <div className="mx-auto grid max-w-7xl grid-cols-1 items-center gap-12 px-6 lg:grid-cols-12 lg:px-10">
            <div className="order-2 lg:order-1 lg:col-span-6">
              <div className="overflow-hidden rounded-2xl border border-[#E7E2DA] bg-white p-3 shadow-sm">
                <img
                  src="/images/nyc-soho.jpg"
                  alt="Mercer & Vine SoHo 18-seat Private Dining Room"
                  loading="lazy"
                  className="aspect-[4/3] w-full rounded-xl object-cover"
                />
                <div className="flex items-center justify-between px-2 pb-1 pt-3 text-xs text-[#57534E]">
                  <span className="font-serif text-sm italic text-[#1C1917]">
                    The Cellar Room · 142 Mercer Street, SoHo
                  </span>
                  <span className="text-[11px] uppercase tracking-[0.16em] text-[#B08D57]">
                    Up to 18 Guests
                  </span>
                </div>
              </div>
            </div>

            <div id="hospitality" className="order-1 lg:order-2 lg:col-span-6">
              <p className="text-xs font-medium uppercase tracking-[0.26em] text-[#B08D57]">
                Private Dining &amp; Etiquette
              </p>
              <h2 className="mt-3 font-serif text-3xl font-normal leading-tight text-[#1C1917] sm:text-4xl">
                Intimate Gatherings &amp; Seamless Arrivals
              </h2>
              <p className="mt-4 text-sm leading-relaxed text-[#44403C]">
                Host milestone dinners, executive tastings, or bespoke wine pairings in our
                candlelit Private Dining Rooms — including SoHo&apos;s glass-enclosed 18-seat
                Cellar Room.
              </p>

              <dl className="mt-8 grid grid-cols-1 gap-5 border-t border-[#E7E2DA] pt-6 sm:grid-cols-2">
                <div>
                  <dt className="text-[11px] font-semibold uppercase tracking-[0.2em] text-[#B08D57]">
                    Attire
                  </dt>
                  <dd className="mt-1 text-sm text-[#44403C]">
                    Smart-elegant evening attire. Jackets encouraged in New York SoHo.
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] font-semibold uppercase tracking-[0.2em] text-[#B08D57]">
                    Arrival &amp; Valet
                  </dt>
                  <dd className="mt-1 text-sm text-[#44403C]">
                    Dedicated evening valet available at all four flagship houses.
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] font-semibold uppercase tracking-[0.2em] text-[#B08D57]">
                    Cellar &amp; Corkage
                  </dt>
                  <dd className="mt-1 text-sm text-[#44403C]">
                    Guests may bring rare vintages not represented on our list ($55–$65 corkage).
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] font-semibold uppercase tracking-[0.2em] text-[#B08D57]">
                    Private Dining
                  </dt>
                  <dd className="mt-1 text-sm text-[#44403C]">
                    Bespoke menus for 10–18 guests with dedicated sommelier service.
                  </dd>
                </div>
              </dl>

              <div className="mt-8">
                <button
                  id="pdr-inquire-btn"
                  type="button"
                  onClick={() =>
                    onOpenConcierge(
                      "nyc_soho",
                      "Tell me about private dining room availability and minimums in New York SoHo."
                    )
                  }
                  className="inline-flex items-center gap-2 rounded-full border border-[#1C1917] px-5 py-2.5 text-xs font-medium uppercase tracking-[0.16em] text-[#1C1917] transition hover:bg-[#1C1917] hover:text-[#FAF8F5]"
                >
                  <span>Inquire About Private Dining</span>
                  <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </div>
        </section>

        {/* Guest Reflections (Realistic Curated Reviews) */}
        <section id="reviews" className="mx-auto max-w-7xl px-6 py-20 lg:px-10 lg:py-28">
          <div className="flex flex-col justify-between gap-4 border-b border-[#E7E2DA] pb-8 md:flex-row md:items-end">
            <div>
              <p className="text-xs font-medium uppercase tracking-[0.26em] text-[#B08D57]">
                Guest Reflections
              </p>
              <h2 className="mt-3 font-serif text-3xl font-normal tracking-tight text-[#1C1917] sm:text-4xl">
                Evenings Remembered
              </h2>
            </div>
            <div className="flex items-center gap-2 text-xs text-[#57534E]">
              <div className="flex items-center gap-0.5 text-[#B08D57]" aria-label="4.9 out of 5 stars">
                {[0, 1, 2, 3, 4].map((i) => (
                  <Star key={i} className="h-3.5 w-3.5 fill-current" />
                ))}
              </div>
              <span className="font-medium text-[#1C1917]">4.9 / 5</span>
              <span>across 1,840 verified evenings</span>
            </div>
          </div>

          <div className="mt-12 grid grid-cols-1 gap-8 md:grid-cols-2">
            {GUEST_REVIEWS.map((review) => (
              <figure
                key={review.author}
                className="flex flex-col justify-between rounded-2xl border border-[#E7E2DA] bg-white p-7 shadow-[0_6px_24px_rgba(28,25,23,0.03)]"
              >
                <div>
                  <Quote className="h-5 w-5 text-[#B08D57]/60" />
                  <blockquote className="mt-4 font-serif text-lg leading-relaxed text-[#1C1917]">
                    &ldquo;{review.quote}&rdquo;
                  </blockquote>
                </div>
                <figcaption className="mt-6 flex items-center justify-between border-t border-[#F0ECE4] pt-4 text-xs">
                  <div>
                    <p className="font-medium text-[#1C1917]">{review.author}</p>
                    <p className="text-[#78716C]">{review.occasion}</p>
                  </div>
                  <span className="text-[11px] uppercase tracking-[0.16em] text-[#B08D57]">
                    {review.location}
                  </span>
                </figcaption>
              </figure>
            ))}
          </div>
        </section>
      </main>

      {/* Luxury Editorial Footer */}
      <footer className="border-t border-[#E7E2DA] bg-[#1C1917] text-[#E7E2DA]">
        <div className="mx-auto max-w-7xl px-6 py-14 lg:px-10">
          <div className="flex flex-col justify-between gap-8 border-b border-[#FAF8F5]/10 pb-10 md:flex-row md:items-end">
            <div>
              <p className="font-serif text-2xl tracking-[0.14em] text-[#FAF8F5]">
                MERCER &amp; VINE
              </p>
              <p className="mt-1 text-xs uppercase tracking-[0.24em] text-[#B08D57]">
                New York · San Francisco · Chicago · Miami
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                onClick={() => onOpenConcierge(selectedOutletId)}
                className="rounded-full bg-[#B08D57] px-5 py-2.5 text-xs font-medium uppercase tracking-[0.16em] text-[#FAF8F5] transition hover:bg-[#9C7A46]"
              >
                Speak with Concierge
              </button>
              <button
                id="footer-glassbox-btn"
                type="button"
                onClick={onOpenGlassBox}
                className="inline-flex items-center gap-1.5 rounded-full border border-[#FAF8F5]/20 px-4 py-2.5 text-xs text-[#D6D3D1] transition hover:border-[#B08D57] hover:text-[#FAF8F5]"
              >
                <SlidersHorizontal className="h-3.5 w-3.5 text-[#B08D57]" />
                <span>Glass-Box Inspector</span>
              </button>
            </div>
          </div>

          <div className="mt-8 flex flex-col justify-between gap-3 text-xs text-[#A8A29E] sm:flex-row">
            <p>© {new Date().getFullYear()} Mercer &amp; Vine Hospitality Group. All rights reserved.</p>
            <p>Evening Dining · Private Cellar Rooms · English &amp; Español Hospitality</p>
          </div>
        </div>
      </footer>
    </div>
  );
};
