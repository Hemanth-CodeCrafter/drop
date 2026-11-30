-- Optional initial shared shift definitions observed in tracker; run as migration owner.
INSERT INTO "drop".shift(id,name,start_time,end_time) VALUES
(gen_random_uuid(),'Morning','08:00','14:00'),(gen_random_uuid(),'Afternoon','14:00','20:00'),
(gen_random_uuid(),'Night','20:00','02:00'),(gen_random_uuid(),'Early morning','02:00','08:00') ON CONFLICT (name) DO NOTHING;
