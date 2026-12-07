DELETE FROM public.adsb_observations WHERE TRUE;
DELETE FROM public.flights WHERE TRUE;
DELETE FROM public.match_issues WHERE TRUE;
DELETE FROM public.route_library WHERE TRUE;
DELETE FROM public.ingest_batches WHERE TRUE;
DELETE FROM flight_match_results WHERE TRUE;

SELECT COUNT(*) FROM public.adsb_observations ao;
SELECT COUNT(*) FROM public.flights fl ;
SELECT COUNT(*) FROM public.match_issues mi ;
SELECT COUNT(*) FROM public.route_library rl ;
SELECT COUNT(*) FROM public.ingest_batches ib ;
SELECT count(*) FROM flight_match_results fmr;


DROP TABLE "public"."adsb_observations";
DROP TABLE "public"."airports_od";
DROP TABLE "public"."flights";
DROP TABLE "public"."ingest_batches";
DROP TABLE "public"."match_issues";
DROP TABLE "public"."route_library";

CREATE INDEX IF NOT EXISTS idx_flight_match_results_graph_flight_key
ON public.flight_match_results (graph_id, public.flight_key_for(movement, flight_id));