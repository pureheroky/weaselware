// Read-only sensor bridge. No fan controls, clock changes, or driver installation.
using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;
using System.Security.Principal;
using System.Text;
using System.Web.Script.Serialization;
using LibreHardwareMonitor.Hardware;

internal static class Program
{
    private static readonly Dictionary<SensorType, string> Units = new Dictionary<SensorType, string>
    {
        { SensorType.Temperature, "°C" }, { SensorType.Fan, "RPM" },
        { SensorType.Power, "W" }, { SensorType.Voltage, "V" },
        { SensorType.Load, "%" }, { SensorType.Clock, "MHz" },
        { SensorType.Data, "GiB" }, { SensorType.SmallData, "MiB" }
    };

    private static void ReadHardware(IHardware hardware, List<object> readings, List<string> notes)
    {
        try
        {
            hardware.Update();
            foreach (var sensor in hardware.Sensors)
            {
                string unit;
                if (!Units.TryGetValue(sensor.SensorType, out unit)) continue;
                double? value = sensor.Value;
                if (value.HasValue && (double.IsNaN(value.Value) || double.IsInfinity(value.Value))) value = null;
                readings.Add(new { key = sensor.Identifier.ToString(), device = hardware.Name,
                    name = sensor.Name, kind = sensor.SensorType.ToString().ToLowerInvariant(), value,
                    unit, source = "LibreHardwareMonitor 0.9.6", group = hardware.HardwareType.ToString() });
            }
        }
        catch (Exception error) { notes.Add(hardware.Name + ": " + error.Message); }
        foreach (var child in hardware.SubHardware) ReadHardware(child, readings, notes);
    }

    private static int Main(string[] args)
    {
        using (var input = new StreamReader(Console.OpenStandardInput(), new UTF8Encoding(false), false))
        using (var output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush = true })
            return Run(args, input, output);
    }

    private static int Run(string[] args, StreamReader input, StreamWriter output)
    {
        var json = new JavaScriptSerializer { MaxJsonLength = 4 * 1024 * 1024 };
        if (Array.IndexOf(args, "--self-test") >= 0)
        {
            output.WriteLine(json.Serialize(new { protocol = 1, source = "LibreHardwareMonitor 0.9.6", sensors = new object[0], notes = new string[0] }));
            return 0;
        }
        var computer = new Computer { IsCpuEnabled = true, IsGpuEnabled = true,
            IsMotherboardEnabled = true, IsMemoryEnabled = true, IsBatteryEnabled = true,
            IsStorageEnabled = false, IsControllerEnabled = false, IsNetworkEnabled = false };
        try
        {
            computer.Open();
            string command;
            while ((command = input.ReadLine()) != null && command != "quit")
            {
                if (command != "sample") continue;
                var readings = new List<object>();
                var notes = new List<string>();
                foreach (var hardware in computer.Hardware) ReadHardware(hardware, readings, notes);
                if (!computer.Hardware.Any(h => h.HardwareType == HardwareType.Cpu &&
                    h.Sensors.Any(s => s.SensorType == SensorType.Temperature && s.Value.HasValue)))
                    notes.Add("CPU temperature is unavailable. CPU access can require the signed PawnIO driver and administrator rights.");
                using (var identity = WindowsIdentity.GetCurrent())
                {
                    if (!new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator))
                        notes.Add("Some CPU, motherboard and fan sensors need administrator rights and the signed PawnIO driver.");
                }
                output.WriteLine(json.Serialize(new { protocol = 1, sensors = readings, notes }));
                output.Flush();
            }
            return 0;
        }
        catch (Exception error)
        {
            output.WriteLine(json.Serialize(new { protocol = 1, sensors = new object[0], notes = new[] { error.Message } }));
            return 1;
        }
        finally { computer.Close(); }
    }
}
