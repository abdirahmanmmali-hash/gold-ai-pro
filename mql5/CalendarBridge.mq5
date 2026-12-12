//+------------------------------------------------------------------+
//| CalendarBridge.mq5 - exports the MT5 economic calendar to CSV.   |
//| READ-ONLY: it never trades. Attach to ANY chart (e.g. XAUUSD).   |
//| Output: <MT5 Common>\Files\gold_calendar.csv  (';' separated)    |
//| Times are written as broker SERVER epoch seconds; the Python     |
//| importer converts them to UTC.                                   |
//+------------------------------------------------------------------+
#property copyright "Gold AI Pro"
#property version   "1.00"

input int    RefreshMinutes = 5;
input int    DaysBack       = 3;
input int    DaysForward    = 14;
input string FileName       = "gold_calendar.csv";

int OnInit()
  {
   EventSetTimer(RefreshMinutes * 60);
   ExportCalendar();
   return(INIT_SUCCEEDED);
  }

void OnDeinit(const int reason) { EventKillTimer(); }
void OnTimer()                  { ExportCalendar(); }
void OnTick()                   { }

string Clean(string s)
  {
   StringReplace(s, ";", ",");
   StringReplace(s, "\n", " ");
   StringReplace(s, "\r", " ");
   return s;
  }

void ExportCalendar()
  {
   MqlCalendarValue values[];
   datetime now  = TimeTradeServer();
   datetime from = now - DaysBack * 86400;
   datetime to   = now + DaysForward * 86400;
   if(CalendarValueHistory(values, from, to) < 0)
     {
      Print("CalendarBridge: CalendarValueHistory failed, error ", GetLastError());
      return;
     }
   int h = FileOpen(FileName, FILE_WRITE | FILE_CSV | FILE_ANSI | FILE_COMMON, ';');
   if(h == INVALID_HANDLE)
     {
      Print("CalendarBridge: cannot open file, error ", GetLastError());
      return;
     }
   FileWrite(h, "value_id", "server_epoch", "country", "currency", "importance",
             "title", "actual", "forecast", "previous");
   int written = 0;
   for(int i = 0; i < ArraySize(values); i++)
     {
      MqlCalendarEvent ev;
      if(!CalendarEventById(values[i].event_id, ev)) continue;
      MqlCalendarCountry c;
      if(!CalendarCountryById(ev.country_id, c)) continue;
      string actual   = values[i].HasActualValue()   ? DoubleToString(values[i].GetActualValue(), 4)   : "";
      string forecast = values[i].HasForecastValue() ? DoubleToString(values[i].GetForecastValue(), 4) : "";
      string previous = values[i].HasPreviousValue() ? DoubleToString(values[i].GetPreviousValue(), 4) : "";
      FileWrite(h, (string)values[i].id, (string)(long)values[i].time, c.code, c.currency,
                (string)(int)ev.importance, Clean(ev.name), actual, forecast, previous);
      written++;
     }
   FileClose(h);
   Print("CalendarBridge: wrote ", written, " events");
  }
