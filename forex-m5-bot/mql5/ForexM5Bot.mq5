//+------------------------------------------------------------------+
//| ForexM5Bot.mq5                                                   |
//| Stratégie M5 multi-paires : cassure de Londres (module A)        |
//| + pullback dans la tendance H1 (module B).                       |
//|                                                                  |
//| Logique de référence : research/strategy.py (même règles).       |
//| Attacher UNE seule fois, sur un graphique EURUSD M5.             |
//| L'EA trade lui-même toutes les paires de InpSymbols.             |
//+------------------------------------------------------------------+
#property copyright "ForexM5Bot"
#property version   "1.00"
#property description "London Breakout + Trend Pullback, M5, multi-paires, risque fixe en % du compte."

#include <Trade\Trade.mqh>

enum ENUM_DST_RULE { DST_US = 0, DST_EU = 1, DST_NONE = 2 };

//--- Symboles et heure du broker
input group "Symboles et heure du broker"
input string        InpSymbols          = "EURUSD,GBPUSD,USDJPY"; // Paires tradées
input string        InpSymbolSuffix     = "";      // Suffixe du broker (ex. ".m" ou "pro")
input int           InpServerGmtBase    = 2;       // Décalage GMT du serveur en hiver
input ENUM_DST_RULE InpDstRule          = DST_US;  // Règle d'heure d'été du serveur
input long          InpMagic            = 260500;  // Numéro magique (A = +1, B = +2)

//--- Risque
input group "Risque (protection du compte)"
input double InpRiskPct          = 0.75;  // Risque par trade, en % du solde
input double InpDailyLossPct     = 3.0;   // Perte journalière max (%), puis arrêt jusqu'au lendemain
input double InpMaxDDPct         = 15.0;  // Drawdown max depuis le plus haut (%), puis arrêt total
input int    InpMaxPositions     = 3;     // Positions simultanées max (toutes paires)
input int    InpMaxSameUSD       = 2;     // Positions max dans le même sens sur le dollar
input double InpMinLotRiskMult   = 1.5;   // Lot minimum accepté s'il risque au plus X fois la cible
input bool   InpResetKillSwitch  = false; // Mettre à true une fois pour réarmer après un arrêt total

//--- Module A
input group "Module A : cassure du range asiatique (heures de Londres)"
input bool   InpAEnabled       = true;
input string InpARangeStart    = "00:00";
input string InpAStart         = "07:00";
input string InpAEnd           = "10:30";
input string InpAExit          = "16:00";
input double InpAMinWidthAtr   = 0.15;  // largeur min du range / ATR(D1,14)
input double InpAMaxWidthAtr   = 0.60;  // largeur max du range / ATR(D1,14)
input double InpAMinWidthPips  = 10.0;
input double InpABufferPips    = 1.0;
input double InpASlFrac        = 0.5;   // stop = 50 % du range
input double InpATpR           = 2.0;   // objectif = 2R
input bool   InpATrendFilter   = true;
input int    InpAMinBars       = 60;

//--- Module B
input group "Module B : pullback dans la tendance H1"
input bool   InpBEnabled       = true;
input string InpBStart         = "07:00";
input string InpBEnd           = "15:30";
input string InpBExit          = "19:00";
input double InpBAdxMin        = 20.0;
input int    InpBLookback      = 6;
input double InpBRsiPull       = 40.0;
input int    InpBSwingBars     = 10;
input double InpBSlAtrBuf      = 0.3;
input double InpBMinStopPips   = 6.0;
input double InpBMaxStopAtr    = 4.0;
input double InpBTpR           = 2.0;
input int    InpBCooldownBars  = 6;

//--- Gestion commune
input group "Gestion et filtres"
input double InpBeAtR             = 1.0;   // stop au break-even à +1R
input double InpBeOffsetPips      = 0.5;
input double InpMaxSpreadPips     = 2.0;
input int    InpMaxSlippagePoints = 20;
input double InpNoEntryGmtFrom    = 20.5;  // pas d'entrée de 20:30 à 23:00 GMT (rollover)
input double InpNoEntryGmtTo      = 23.0;
input double InpFridayLastEntry   = 16.0;  // vendredi : dernière entrée à 16:00 GMT
input double InpFridayCloseGmt    = 20.0;  // vendredi : tout fermer à 20:00 GMT
input bool   InpNewsFilter        = true;  // live uniquement (le calendrier n'existe pas dans le testeur)
input int    InpNewsMinBefore     = 30;
input int    InpNewsMinAfter      = 30;

//+------------------------------------------------------------------+
struct SymState
  {
   string            sym;
   double            pip;
   int               hEma20, hEma50, hRsi, hAtr, hH1Ema50, hH1Ema200, hH1Adx, hD1Atr;
   datetime          lastBar;
   int               aSetupDay;     // jour de Londres (AAAAMMJJ) dont le range est calculé
   bool              aValid;
   double            aBuy, aSell, aSlDist;
   int               aFails;
   datetime          lossBarTime;   // barre M5 de la dernière perte du module B
   datetime          newsCheckedAt;
   bool              newsBlocked;
  };

SymState g[];
CTrade   trade;
int      g_aRs, g_aSt, g_aEn, g_aEx, g_bSt, g_bEn, g_bEx;
string   GV_PEAK, GV_KILL, GV_DAY, GV_DAYBAL;

//+------------------------------------------------------------------+
//| Heure : serveur -> GMT -> Londres (identique à research/fx_time) |
//+------------------------------------------------------------------+
int HHMM(string s)
  {
   string p[];
   if(StringSplit(s, ':', p) != 2) return -1;
   return (int)StringToInteger(p[0]) * 60 + (int)StringToInteger(p[1]);
  }

int DayOfWeekOf(int y, int m, int d)
  {
   MqlDateTime t; ZeroMemory(t);
   t.year = y; t.mon = m; t.day = d;
   MqlDateTime o; TimeToStruct(StructToTime(t), o);
   return o.day_of_week; // 0 = dimanche
  }

int NthSunday(int y, int m, int n)
  {
   int first = 1 + (7 - DayOfWeekOf(y, m, 1)) % 7;
   return first + 7 * (n - 1);
  }

int LastSunday(int y, int m)
  {
   int days[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
   int last = days[m - 1];
   return last - DayOfWeekOf(y, m, last);
  }

bool IsUsDst(int y, int m, int d)
  {
   int key = m * 100 + d;
   return key >= 300 + NthSunday(y, 3, 2) && key < 1100 + NthSunday(y, 11, 1);
  }

bool IsEuDst(int y, int m, int d)
  {
   int key = m * 100 + d;
   return key >= 300 + LastSunday(y, 3) && key < 1000 + LastSunday(y, 10);
  }

datetime ServerToGmt(datetime t)
  {
   MqlDateTime d; TimeToStruct(t, d);
   int off = InpServerGmtBase;
   if(InpDstRule == DST_US && IsUsDst(d.year, d.mon, d.day)) off++;
   if(InpDstRule == DST_EU && IsEuDst(d.year, d.mon, d.day)) off++;
   return t - off * 3600;
  }

datetime GmtToLondon(datetime gmt)
  {
   MqlDateTime d; TimeToStruct(gmt, d);
   return gmt + (IsEuDst(d.year, d.mon, d.day) ? 3600 : 0);
  }

void LondonOf(datetime server, int &dayKey, int &minutes)
  {
   MqlDateTime d; TimeToStruct(GmtToLondon(ServerToGmt(server)), d);
   dayKey  = d.year * 10000 + d.mon * 100 + d.day;
   minutes = d.hour * 60 + d.min;
  }

void GmtOf(datetime server, int &dow, double &hour)
  {
   MqlDateTime d; TimeToStruct(ServerToGmt(server), d);
   dow  = d.day_of_week;
   hour = d.hour + d.min / 60.0;
  }

//+------------------------------------------------------------------+
//| Outils                                                           |
//+------------------------------------------------------------------+
bool Buf(int handle, int start, int count, double &out[])
  {
   ArraySetAsSeries(out, true);
   return CopyBuffer(handle, 0, start, count, out) == count;
  }

double Val(int handle, int shift)
  {
   double b[];
   if(!Buf(handle, shift, 1, b)) return EMPTY_VALUE;
   return b[0];
  }

bool IsOurMagic(long magic) { return magic == InpMagic + 1 || magic == InpMagic + 2; }

int UsdSide(string sym, int dir)
  {
   string s = StringSubstr(sym, 0, 6);
   if(StringSubstr(s, 0, 3) == "USD") return dir;
   if(StringSubstr(s, 3, 3) == "USD") return -dir;
   return 0;
  }

// Nombre de positions de l'EA ; sameUsd = positions dans le sens usdSide ; onSym = position sur sym
int CountPositions(string sym, int usdSide, int &sameUsd, bool &onSym)
  {
   int n = 0; sameUsd = 0; onSym = false;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong t = PositionGetTicket(i);
      if(t == 0 || !IsOurMagic(PositionGetInteger(POSITION_MAGIC))) continue;
      n++;
      string ps = PositionGetString(POSITION_SYMBOL);
      int dir = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY ? 1 : -1;
      if(ps == sym) onSym = true;
      if(usdSide != 0 && UsdSide(ps, dir) == usdSide) sameUsd++;
     }
   return n;
  }

void CloseAllOurPositions(string why)
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong t = PositionGetTicket(i);
      if(t == 0 || !IsOurMagic(PositionGetInteger(POSITION_MAGIC))) continue;
      if(!trade.PositionClose(t, InpMaxSlippagePoints))
         PrintFormat("ERREUR fermeture #%I64u (%s) : code %u", t, why, trade.ResultRetcode());
      else
         PrintFormat("Fermeture #%I64u : %s", t, why);
     }
  }

//+------------------------------------------------------------------+
//| Protection du compte                                             |
//+------------------------------------------------------------------+
bool g_dayBlocked = false;

// Retourne true si l'EA peut ouvrir de nouvelles positions.
bool AccountGuard()
  {
   double bal = AccountInfoDouble(ACCOUNT_BALANCE);
   double eq  = AccountInfoDouble(ACCOUNT_EQUITY);
   if(GlobalVariableGet(GV_KILL) > 0) return false;

   double peak = MathMax(GlobalVariableGet(GV_PEAK), bal);
   GlobalVariableSet(GV_PEAK, peak);
   if(peak > 0 && (peak - eq) / peak * 100.0 >= InpMaxDDPct)
     {
      GlobalVariableSet(GV_KILL, 1);
      CloseAllOurPositions("coupe-circuit drawdown");
      Alert(StringFormat("ForexM5Bot ARRÊT TOTAL : drawdown de %.1f %% atteint. Réarmer avec InpResetKillSwitch.",
                         (peak - eq) / peak * 100.0));
      return false;
     }

   MqlDateTime d; TimeToStruct(TimeCurrent(), d);
   double dayKey = d.year * 10000 + d.mon * 100 + d.day;
   if(GlobalVariableGet(GV_DAY) != dayKey)
     {
      GlobalVariableSet(GV_DAY, dayKey);
      GlobalVariableSet(GV_DAYBAL, bal);
      g_dayBlocked = false;
     }
   double dayStart = GlobalVariableGet(GV_DAYBAL);
   if(!g_dayBlocked && dayStart > 0 && (dayStart - eq) / dayStart * 100.0 >= InpDailyLossPct)
     {
      g_dayBlocked = true;
      CloseAllOurPositions("perte journalière max");
      Print("Perte journalière maximale atteinte : plus de trade jusqu'à demain.");
     }
   return !g_dayBlocked;
  }

//+------------------------------------------------------------------+
//| Filtre actualités (calendrier économique MQL5, live uniquement)  |
//+------------------------------------------------------------------+
bool NewsBlocked(SymState &s)
  {
   if(!InpNewsFilter || MQLInfoInteger(MQL_TESTER)) return false;
   datetime now = TimeCurrent();
   if(now - s.newsCheckedAt < 300) return s.newsBlocked;
   s.newsCheckedAt = now;
   s.newsBlocked = false;
   string cur[2];
   cur[0] = SymbolInfoString(s.sym, SYMBOL_CURRENCY_BASE);
   cur[1] = SymbolInfoString(s.sym, SYMBOL_CURRENCY_PROFIT);
   for(int c = 0; c < 2 && !s.newsBlocked; c++)
     {
      MqlCalendarValue v[];
      if(CalendarValueHistory(v, now - InpNewsMinAfter * 60, now + InpNewsMinBefore * 60, NULL, cur[c]) <= 0)
         continue;
      for(int i = 0; i < ArraySize(v); i++)
        {
         MqlCalendarEvent ev;
         if(CalendarEventById(v[i].event_id, ev) && ev.importance == CALENDAR_IMPORTANCE_HIGH)
           {
            s.newsBlocked = true;
            PrintFormat("%s : actualité importante (%s) : pas de nouvelle entrée.", s.sym, ev.name);
            break;
           }
        }
     }
   return s.newsBlocked;
  }

//+------------------------------------------------------------------+
//| Conditions communes d'entrée                                     |
//+------------------------------------------------------------------+
bool CanEnter(SymState &s, int dir, bool guardOk)
  {
   if(!guardOk) return false;
   double ask = SymbolInfoDouble(s.sym, SYMBOL_ASK), bid = SymbolInfoDouble(s.sym, SYMBOL_BID);
   if(ask <= 0 || bid <= 0 || (ask - bid) > InpMaxSpreadPips * s.pip) return false;
   int dow; double gh; GmtOf(TimeCurrent(), dow, gh);
   if(dow == 0 || dow == 6) return false;
   if(dow == 5 && gh >= InpFridayLastEntry) return false;
   if(gh >= InpNoEntryGmtFrom && gh < InpNoEntryGmtTo) return false;
   int same; bool onSym;
   int n = CountPositions(s.sym, UsdSide(s.sym, dir), same, onSym);
   if(onSym || n >= InpMaxPositions || same >= InpMaxSameUSD) return false;
   if(NewsBlocked(s)) return false;
   return true;
  }

//+------------------------------------------------------------------+
//| Taille de position : risque fixe en % du solde                   |
//+------------------------------------------------------------------+
double LotsForRisk(string sym, int dir, double entry, double sl)
  {
   double loss1 = 0;
   ENUM_ORDER_TYPE type = dir > 0 ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   if(!OrderCalcProfit(type, sym, 1.0, entry, sl, loss1) || loss1 >= 0) return 0;
   loss1 = -loss1; // perte pour 1 lot si le stop est touché
   double risk = AccountInfoDouble(ACCOUNT_BALANCE) * InpRiskPct / 100.0;
   double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   double vmax = SymbolInfoDouble(sym, SYMBOL_VOLUME_MAX);
   double lots = MathFloor(risk / loss1 / step) * step;
   if(lots < vmin)
     {
      if(vmin * loss1 <= risk * InpMinLotRiskMult) lots = vmin;
      else
        {
         PrintFormat("%s : trade ignoré, le lot minimum risquerait %.2f (cible %.2f).", sym, vmin * loss1, risk);
         return 0;
        }
     }
   lots = MathMin(lots, vmax);
   double margin = 0;
   if(OrderCalcMargin(type, sym, lots, entry, margin) && margin > AccountInfoDouble(ACCOUNT_MARGIN_FREE) * 0.5)
     {
      PrintFormat("%s : trade ignoré, marge insuffisante (%.2f requis).", sym, margin);
      return 0;
     }
   return NormalizeDouble(lots, 2);
  }

bool Open(SymState &s, int module, int dir, double sl, double tpR)
  {
   int digits = (int)SymbolInfoInteger(s.sym, SYMBOL_DIGITS);
   double point = SymbolInfoDouble(s.sym, SYMBOL_POINT);
   double entry = dir > 0 ? SymbolInfoDouble(s.sym, SYMBOL_ASK) : SymbolInfoDouble(s.sym, SYMBOL_BID);
   double risk = (entry - sl) * dir;
   double minDist = (SymbolInfoInteger(s.sym, SYMBOL_TRADE_STOPS_LEVEL) + 2) * point;
   if(risk <= minDist) { PrintFormat("%s : stop trop proche, trade ignoré.", s.sym); return false; }
   double tp = entry + dir * tpR * risk;
   double lots = LotsForRisk(s.sym, dir, entry, sl);
   if(lots <= 0) return false;
   trade.SetExpertMagicNumber(InpMagic + module);
   trade.SetTypeFillingBySymbol(s.sym);
   string cmt = module == 1 ? "M5Bot A" : "M5Bot B";
   bool ok = dir > 0 ? trade.Buy(lots, s.sym, 0, NormalizeDouble(sl, digits), NormalizeDouble(tp, digits), cmt)
                     : trade.Sell(lots, s.sym, 0, NormalizeDouble(sl, digits), NormalizeDouble(tp, digits), cmt);
   uint rc = trade.ResultRetcode();
   if(!ok || (rc != TRADE_RETCODE_DONE && rc != TRADE_RETCODE_PLACED))
     {
      PrintFormat("ERREUR ouverture %s %s : code %u (%s)", s.sym, dir > 0 ? "achat" : "vente", rc,
                  trade.ResultRetcodeDescription());
      return false;
     }
   PrintFormat("OUVERTURE %s %s %s lots=%.2f entrée=%.*f stop=%.*f objectif=%.*f risque=%.1f pips",
               cmt, s.sym, dir > 0 ? "ACHAT" : "VENTE", lots, digits, entry, digits, sl, digits, tp, risk / s.pip);
   return true;
  }

//+------------------------------------------------------------------+
//| Gestion des positions ouvertes                                   |
//+------------------------------------------------------------------+
void ManagePositions(SymState &s, bool newBar, datetime barTime)
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong t = PositionGetTicket(i);
      if(t == 0 || PositionGetString(POSITION_SYMBOL) != s.sym) continue;
      long magic = PositionGetInteger(POSITION_MAGIC);
      if(!IsOurMagic(magic)) continue;
      int dir = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY ? 1 : -1;
      double entry = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl = PositionGetDouble(POSITION_SL), tp = PositionGetDouble(POSITION_TP);

      if(newBar) // sorties temporelles, à l'ouverture de chaque barre M5
        {
         int openDay, openMin, nowDay, nowMin, dow; double gh;
         LondonOf((datetime)PositionGetInteger(POSITION_TIME), openDay, openMin);
         LondonOf(barTime, nowDay, nowMin);
         GmtOf(barTime, dow, gh);
         int exitMin = magic == InpMagic + 1 ? g_aEx : g_bEx;
         if(nowMin >= exitMin || nowDay != openDay || (dow == 5 && gh >= InpFridayCloseGmt))
           {
            if(trade.PositionClose(t, InpMaxSlippagePoints))
               PrintFormat("Fermeture %s #%I64u : fin de la fenêtre de temps.", s.sym, t);
            else
               PrintFormat("ERREUR fermeture %s #%I64u : code %u", s.sym, t, trade.ResultRetcode());
            continue;
           }
        }

      // Break-even : le risque initial se déduit de l'objectif (objectif = tpR x risque)
      double tpR = magic == InpMagic + 1 ? InpATpR : InpBTpR;
      if(tp <= 0 || tpR <= 0) continue;
      double risk = MathAbs(tp - entry) / tpR;
      double px = dir > 0 ? SymbolInfoDouble(s.sym, SYMBOL_BID) : SymbolInfoDouble(s.sym, SYMBOL_ASK);
      bool beDone = dir > 0 ? sl >= entry : (sl > 0 && sl <= entry);
      if(!beDone && (px - entry) * dir >= InpBeAtR * risk)
        {
         int digits = (int)SymbolInfoInteger(s.sym, SYMBOL_DIGITS);
         double newSl = NormalizeDouble(entry + dir * InpBeOffsetPips * s.pip, digits);
         double minDist = (SymbolInfoInteger(s.sym, SYMBOL_TRADE_STOPS_LEVEL) + 1) * SymbolInfoDouble(s.sym, SYMBOL_POINT);
         if((px - newSl) * dir > minDist && trade.PositionModify(t, newSl, tp))
            PrintFormat("%s #%I64u : stop déplacé au break-even.", s.sym, t);
        }
     }
  }

//+------------------------------------------------------------------+
//| Module A : range asiatique et déclenchement                      |
//+------------------------------------------------------------------+
void SetupRangeA(SymState &s, datetime barTime)
  {
   int day, mins; LondonOf(barTime, day, mins);
   if(s.aSetupDay == day || mins < g_aSt || mins >= g_aEn) return;
   s.aSetupDay = day; s.aValid = false; s.aFails = 0;
   int need = (g_aSt - g_aRs) / 5 + 24;
   MqlRates r[]; ArraySetAsSeries(r, true);
   if(CopyRates(s.sym, PERIOD_M5, 1, need, r) <= 0) return;
   double hi = -DBL_MAX, lo = DBL_MAX; int n = 0;
   for(int k = 0; k < ArraySize(r); k++)
     {
      int d2, m2; LondonOf(r[k].time, d2, m2);
      if(d2 != day || m2 < g_aRs || m2 >= g_aSt) continue;
      hi = MathMax(hi, r[k].high); lo = MathMin(lo, r[k].low); n++;
     }
   double atrD1 = Val(s.hD1Atr, 1);
   if(n < InpAMinBars || atrD1 == EMPTY_VALUE || atrD1 <= 0) return;
   double w = hi - lo;
   if(w < InpAMinWidthAtr * atrD1 || w > InpAMaxWidthAtr * atrD1 || w < InpAMinWidthPips * s.pip)
     {
      PrintFormat("%s : range asiatique hors limites (%.1f pips), pas de cassure aujourd'hui.", s.sym, w / s.pip);
      return;
     }
   double buf = InpABufferPips * s.pip;
   s.aBuy = hi + buf; s.aSell = lo - buf; s.aSlDist = w * InpASlFrac + buf; s.aValid = true;
   PrintFormat("%s : range asiatique %.1f pips, niveaux achat %.5f / vente %.5f", s.sym, w / s.pip, s.aBuy, s.aSell);
  }

void TriggerA(SymState &s, bool guardOk)
  {
   if(!s.aValid) return;
   int day, mins; LondonOf(TimeCurrent(), day, mins);
   if(day != s.aSetupDay || mins < g_aSt || mins >= g_aEn) return;
   string gvDone = "FM5_Adone_" + s.sym;
   if(GlobalVariableGet(gvDone) == day) return;

   double trend = 0;
   if(InpATrendFilter)
     {
      double e50 = Val(s.hH1Ema50, 1), e200 = Val(s.hH1Ema200, 1);
      if(e50 == EMPTY_VALUE || e200 == EMPTY_VALUE) return;
      trend = e50 - e200;
     }
   double ask = SymbolInfoDouble(s.sym, SYMBOL_ASK), bid = SymbolInfoDouble(s.sym, SYMBOL_BID);
   int dir = 0;
   if(ask >= s.aBuy && (!InpATrendFilter || trend > 0)) dir = 1;
   else if(bid <= s.aSell && (!InpATrendFilter || trend < 0)) dir = -1;
   if(dir == 0 || !CanEnter(s, dir, guardOk)) return;

   double entry = dir > 0 ? ask : bid;
   if(Open(s, 1, dir, entry - dir * s.aSlDist, InpATpR))
      GlobalVariableSet(gvDone, day);
   else if(++s.aFails >= 3)
     {
      GlobalVariableSet(gvDone, day);
      PrintFormat("%s : 3 échecs d'ouverture, module A désactivé pour aujourd'hui.", s.sym);
     }
  }

//+------------------------------------------------------------------+
//| Module B : signal sur la barre M5 qui vient de clôturer          |
//+------------------------------------------------------------------+
void SignalB(SymState &s, datetime barTime, bool guardOk)
  {
   int day, mins; LondonOf(barTime - 300, day, mins); // heure de la barre clôturée
   if(mins < g_bSt || mins >= g_bEn) return;
   datetime sigBar = barTime - 300;
   if(s.lossBarTime > 0 && sigBar <= s.lossBarTime + InpBCooldownBars * 300) return;

   int need = MathMax(InpBLookback, InpBSwingBars) + 1;
   double e20[], e50[], rs[], at[];
   MqlRates r[]; ArraySetAsSeries(r, true);
   if(!Buf(s.hEma20, 1, need, e20) || !Buf(s.hEma50, 1, 1, e50) || !Buf(s.hRsi, 1, InpBLookback, rs)
      || !Buf(s.hAtr, 1, 1, at) || CopyRates(s.sym, PERIOD_M5, 1, need, r) != need) return;
   double h50 = Val(s.hH1Ema50, 1), h200 = Val(s.hH1Ema200, 1), adx = Val(s.hH1Adx, 1);
   double hcl = iClose(s.sym, PERIOD_H1, 1);
   if(h50 == EMPTY_VALUE || h200 == EMPTY_VALUE || adx == EMPTY_VALUE || hcl <= 0) return;

   bool up = h50 > h200 && hcl > h50 && adx >= InpBAdxMin;
   bool dn = h50 < h200 && hcl < h50 && adx >= InpBAdxMin;
   int sig = 0;
   if(up && e20[0] > e50[0])
     {
      bool touched = false; double rmin = 100;
      for(int k = 0; k < InpBLookback; k++) { if(r[k].low <= e20[k]) touched = true; rmin = MathMin(rmin, rs[k]); }
      if(touched && rmin <= InpBRsiPull && r[0].close > e20[0] && r[0].close > r[1].high && r[0].close > r[0].open)
         sig = 1;
     }
   else if(dn && e20[0] < e50[0])
     {
      bool touched = false; double rmax = 0;
      for(int k = 0; k < InpBLookback; k++) { if(r[k].high >= e20[k]) touched = true; rmax = MathMax(rmax, rs[k]); }
      if(touched && rmax >= 100 - InpBRsiPull && r[0].close < e20[0] && r[0].close < r[1].low && r[0].close < r[0].open)
         sig = -1;
     }
   if(sig == 0 || !CanEnter(s, sig, guardOk)) return;

   double ask = SymbolInfoDouble(s.sym, SYMBOL_ASK), bid = SymbolInfoDouble(s.sym, SYMBOL_BID);
   double spread = ask - bid, ref = sig > 0 ? ask : bid, sl;
   double ext = sig > 0 ? DBL_MAX : -DBL_MAX;
   for(int k = 0; k < InpBSwingBars; k++)
      ext = sig > 0 ? MathMin(ext, r[k].low) : MathMax(ext, r[k].high);
   if(sig > 0) sl = MathMin(ext - InpBSlAtrBuf * at[0], ref - InpBMinStopPips * s.pip);
   else        sl = MathMax(ext + InpBSlAtrBuf * at[0] + spread, ref + InpBMinStopPips * s.pip);
   if(MathAbs(ref - sl) > MathMax(InpBMaxStopAtr * at[0], InpBMinStopPips * s.pip)) return;
   Open(s, 2, sig, sl, InpBTpR);
  }

//+------------------------------------------------------------------+
//| Boucle principale                                                |
//+------------------------------------------------------------------+
void Process()
  {
   bool guardOk = AccountGuard();
   for(int i = 0; i < ArraySize(g); i++)
     {
      datetime bar = iTime(g[i].sym, PERIOD_M5, 0);
      if(bar <= 0) continue;
      bool newBar = bar != g[i].lastBar;
      ManagePositions(g[i], newBar, bar);
      if(newBar)
        {
         g[i].lastBar = bar;
         if(InpBEnabled) SignalB(g[i], bar, guardOk);
         if(InpAEnabled) SetupRangeA(g[i], bar);
        }
      if(InpAEnabled) TriggerA(g[i], guardOk);
     }
   ShowStatus(guardOk);
  }

void ShowStatus(bool guardOk)
  {
   if(MQLInfoInteger(MQL_TESTER) && !MQLInfoInteger(MQL_VISUAL_MODE)) return;
   double peak = GlobalVariableGet(GV_PEAK), eq = AccountInfoDouble(ACCOUNT_EQUITY);
   double dayStart = GlobalVariableGet(GV_DAYBAL);
   string st = GlobalVariableGet(GV_KILL) > 0 ? "ARRÊT TOTAL (drawdown max)" : (guardOk ? "actif" : "en pause jusqu'à demain");
   string txt = StringFormat("ForexM5Bot : %s\nEquity %.2f | Jour %.2f %% | Drawdown %.2f %%\n", st, eq,
                             dayStart > 0 ? (eq - dayStart) / dayStart * 100 : 0,
                             peak > 0 ? (peak - eq) / peak * 100 : 0);
   for(int i = 0; i < ArraySize(g); i++)
      txt += StringFormat("%s : range A %s\n", g[i].sym, g[i].aValid ? StringFormat("%.5f / %.5f", g[i].aBuy, g[i].aSell) : "-");
   Comment(txt);
  }

//+------------------------------------------------------------------+
int OnInit()
  {
   g_aRs = HHMM(InpARangeStart); g_aSt = HHMM(InpAStart); g_aEn = HHMM(InpAEnd); g_aEx = HHMM(InpAExit);
   g_bSt = HHMM(InpBStart); g_bEn = HHMM(InpBEnd); g_bEx = HHMM(InpBExit);
   if(g_aRs < 0 || g_aSt < 0 || g_aEn < 0 || g_aEx < 0 || g_bSt < 0 || g_bEn < 0 || g_bEx < 0)
     { Print("Heure invalide dans les paramètres (format HH:MM)."); return INIT_PARAMETERS_INCORRECT; }
   if(InpRiskPct <= 0 || InpRiskPct > 3) { Print("InpRiskPct doit être entre 0 et 3 %."); return INIT_PARAMETERS_INCORRECT; }
   if(_Period != PERIOD_M5) Print("Conseil : attacher l'EA sur un graphique M5 (il calcule en M5 quoi qu'il arrive).");

   string pre = "FM5_" + IntegerToString(InpMagic) + "_";
   GV_PEAK = pre + "peak"; GV_KILL = pre + "kill"; GV_DAY = pre + "day"; GV_DAYBAL = pre + "daybal";
   if(InpResetKillSwitch)
     {
      GlobalVariableSet(GV_KILL, 0);
      GlobalVariableSet(GV_PEAK, AccountInfoDouble(ACCOUNT_BALANCE));
      Print("Coupe-circuit réarmé. Remettre InpResetKillSwitch à false.");
     }

   string parts[];
   int n = StringSplit(InpSymbols, ',', parts);
   ArrayResize(g, 0);
   for(int i = 0; i < n; i++)
     {
      string sym = parts[i];
      StringTrimLeft(sym); StringTrimRight(sym);
      if(sym == "") continue;
      sym += InpSymbolSuffix;
      if(!SymbolSelect(sym, true)) { PrintFormat("Symbole introuvable : %s", sym); return INIT_FAILED; }
      int k = ArraySize(g); ArrayResize(g, k + 1);
      SymState s;
      s.sym = sym;
      s.lastBar = 0; s.aSetupDay = 0; s.aValid = false; s.aBuy = 0; s.aSell = 0; s.aSlDist = 0;
      s.aFails = 0; s.lossBarTime = 0; s.newsCheckedAt = 0; s.newsBlocked = false;
      s.pip = StringFind(sym, "JPY") >= 0 ? 0.01 : 0.0001;
      s.hEma20   = iMA(sym, PERIOD_M5, 20, 0, MODE_EMA, PRICE_CLOSE);
      s.hEma50   = iMA(sym, PERIOD_M5, 50, 0, MODE_EMA, PRICE_CLOSE);
      s.hRsi     = iRSI(sym, PERIOD_M5, 14, PRICE_CLOSE);
      s.hAtr     = iATR(sym, PERIOD_M5, 14);
      s.hH1Ema50 = iMA(sym, PERIOD_H1, 50, 0, MODE_EMA, PRICE_CLOSE);
      s.hH1Ema200= iMA(sym, PERIOD_H1, 200, 0, MODE_EMA, PRICE_CLOSE);
      s.hH1Adx   = iADXWilder(sym, PERIOD_H1, 14);
      s.hD1Atr   = iATR(sym, PERIOD_D1, 14);
      if(s.hEma20 == INVALID_HANDLE || s.hEma50 == INVALID_HANDLE || s.hRsi == INVALID_HANDLE || s.hAtr == INVALID_HANDLE
         || s.hH1Ema50 == INVALID_HANDLE || s.hH1Ema200 == INVALID_HANDLE || s.hH1Adx == INVALID_HANDLE
         || s.hD1Atr == INVALID_HANDLE)
        { PrintFormat("Indicateurs indisponibles pour %s", sym); return INIT_FAILED; }
      g[k] = s;
     }
   if(ArraySize(g) == 0) { Print("Aucun symbole valide."); return INIT_FAILED; }
   trade.SetDeviationInPoints(InpMaxSlippagePoints);
   EventSetTimer(1);
   PrintFormat("ForexM5Bot démarré sur %d paires, risque %.2f %% par trade.", ArraySize(g), InpRiskPct);
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
   for(int i = 0; i < ArraySize(g); i++)
     {
      IndicatorRelease(g[i].hEma20); IndicatorRelease(g[i].hEma50); IndicatorRelease(g[i].hRsi);
      IndicatorRelease(g[i].hAtr); IndicatorRelease(g[i].hH1Ema50); IndicatorRelease(g[i].hH1Ema200);
      IndicatorRelease(g[i].hH1Adx); IndicatorRelease(g[i].hD1Atr);
     }
   Comment("");
  }

void OnTick()  { Process(); }
void OnTimer() { Process(); }

// Mémorise les pertes du module B (période d'attente avant le prochain signal).
void OnTradeTransaction(const MqlTradeTransaction &trans, const MqlTradeRequest &req, const MqlTradeResult &res)
  {
   if(trans.type != TRADE_TRANSACTION_DEAL_ADD || !HistoryDealSelect(trans.deal)) return;
   if(HistoryDealGetInteger(trans.deal, DEAL_ENTRY) != DEAL_ENTRY_OUT) return;
   if(HistoryDealGetInteger(trans.deal, DEAL_MAGIC) != InpMagic + 2) return;
   double pl = HistoryDealGetDouble(trans.deal, DEAL_PROFIT) + HistoryDealGetDouble(trans.deal, DEAL_SWAP)
               + HistoryDealGetDouble(trans.deal, DEAL_COMMISSION);
   if(pl >= 0) return;
   string sym = HistoryDealGetString(trans.deal, DEAL_SYMBOL);
   for(int i = 0; i < ArraySize(g); i++)
      if(g[i].sym == sym) g[i].lossBarTime = iTime(sym, PERIOD_M5, 0);
  }
//+------------------------------------------------------------------+
