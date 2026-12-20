import { HotkeysProvider } from '@tanstack/react-hotkeys';
import * as React from 'react';
import * as PopoverPrimitive from '@radix-ui/react-popover';
import { cn } from '@/lib/utils';

export const Popover = PopoverPrimitive.Root;
export const PopoverTrigger = PopoverPrimitive.Trigger;

interface PopoverContentProps extends React.ComponentPropsWithoutRef<typeof PopoverPrimitive.Content> { padding?: 'form' | 'menu' | 'none' }

export const PopoverContent = React.forwardRef<
  React.ElementRef<typeof PopoverPrimitive.Content>,
  PopoverContentProps
>(({ className, align = 'start', sideOffset = 6, padding = 'form', children, ...props }, ref) => (
  <PopoverPrimitive.Portal>
    <PopoverPrimitive.Content
      ref={ref}
      align={align}
      sideOffset={sideOffset}
      data-surface="floating"
      data-padding={padding}
      className={cn(
        'z-[2100] w-72 workbench-surface workbench-popover bg-popover text-popover-foreground outline-none',
        className,
      )}
      {...props}
    >
      <HotkeysProvider scope="popover" exclusive>{children}</HotkeysProvider>
    </PopoverPrimitive.Content>
  </PopoverPrimitive.Portal>
));
PopoverContent.displayName = PopoverPrimitive.Content.displayName;
