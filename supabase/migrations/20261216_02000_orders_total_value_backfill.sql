-- orders.total_value was never set by any writer, so every row said 0 and the trade
-- journal and daily report summed to nothing. Writers now fill it from the fill; this
-- backfills existing filled rows the same way. Rows that already carry a value are left.
UPDATE public.orders
SET total_value = ROUND((average_price * filled_quantity)::numeric, 2)
WHERE COALESCE(total_value, 0) = 0
  AND COALESCE(filled_quantity, 0) > 0
  AND COALESCE(average_price, 0) > 0;
